"""qa_auditor.py — the QA AUDITOR: checks the finished results before anyone relies on them.

The ER adjudicator MAKES decisions; the QA auditor CHECKS them (maker / checker).
It never reads the answer key: it only looks for things that look wrong inside our own data.

Part 1 — code checks (always run). Each check is one INSERT ... SELECT into breach_qa_findings:
    critical  two_dobs / two_ssns   one person with two DOBs or SSNs (wrong merge?)
    critical  shared_ssn            one SSN on two people (missed merge?)
    warning   staff_email           a company email on an affected person
    warning   empty_exposure        an exposure row with no documents or no PII types
    warning   unreadable_doc        a quarantined document: exposure inside it is unknown
    warning   unlinked_findings     findings that belong to a person but are linked to nobody
    info      open_review           a decision still waiting for a human

Part 2 — the QA AGENT (with --agent): for each unlinked finding, an LLM with read-only tools proposes
who it belongs to (link / staff / nobody / unsure). The LLM comes from the router (app/llm_router.py):
the CHEAP model answers first; if its answer would not be applied (see below), the STRONG model looks at
the same finding ONCE, in a fresh conversation. The LLM's word alone never closes a finding:
    link    confidence >= 0.70 AND verified by code (person has the value, has the owner's email,
            or is the only / the only fitting person in the document), never a 2nd SSN/DOB  -> linked
    staff   confidence >= 0.85 AND verified by code (company email, or the owner matches a staff
            name in the same document)                                                       -> closed as staff
    nobody  always human review (dropping data is never automatic)
    anything else (unsure, low confidence, not verified, no answer, error)                   -> human review
Every answer is saved in breach_qa_findings (with extraction_id), so a finding is never asked twice.
Every LLM request is logged in breach_llm_calls (one conversation_id per finding).

Run from the backend folder:
    python -m app.agents.qa_auditor                      code checks only
    python -m app.agents.qa_auditor --agent              agent on unlinked findings, then the code checks
    python -m app.agents.qa_auditor --agent --limit 5 --verbose
After --agent linked findings, rebuild the exposure table: python -m app.exposure.build_exposure
"""

import json
import os
import sys
import uuid
from collections import Counter
from typing import Literal

import psycopg
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from app.agents.er_tools import current_person
from app.agents.qa_tools import (find_person_by_name, find_person_by_value, finding_row, get_finding,
                                 name_fits, names_of, people_in_document, people_with_value)
from app.entity_resolution.match_people import attach, flag_for_review, get_or_create_mention, log
from app.entity_resolution.names import clean_name
from app.llm_router import Tool, assistant_message, cheap, strong, tool_message

load_dotenv()

DB_URL = (os.getenv("DATABASE_URL_DIRECT") or os.environ["DATABASE_URL"]).replace(
    "postgresql+psycopg://", "postgresql://")
ORG_EMAIL_DOMAIN = os.getenv("ORG_EMAIL_DOMAIN", "northwind-meridian.example")
MAX_STEPS = 4
CONFIDENT = 0.85
VERIFIED_OK = 0.70

CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS breach_qa_findings (
    id               BIGSERIAL PRIMARY KEY,
    check_name       TEXT NOT NULL,
    severity         TEXT NOT NULL,
    person_id        BIGINT,
    other_person_id  BIGINT,
    document_id      BIGINT,
    message          TEXT NOT NULL,
    suggested_action TEXT NOT NULL,
    found_by         TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'open',
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE breach_qa_findings ADD COLUMN IF NOT EXISTS extraction_id BIGINT;
CREATE INDEX IF NOT EXISTS breach_qa_findings_severity_idx ON breach_qa_findings(severity, status);
CREATE INDEX IF NOT EXISTS breach_qa_findings_extraction_idx ON breach_qa_findings(extraction_id);
"""


# ═════════════════════════════ PART 1: CODE CHECKS ═════════════════════════════
PERSON_VALUES = """
    SELECT m.person_id, v.pii_type, v.value
    FROM breach_mentions m
    JOIN breach_mention_values v ON v.mention_id = m.id
    JOIN breach_people p ON p.id = m.person_id
    WHERE p.merged_into IS NULL
"""

INSERT = """INSERT INTO breach_qa_findings
            (check_name, severity, person_id, other_person_id, document_id, message, suggested_action, found_by)"""

CHECKS = [
    ("two_dobs", f"""
        SELECT 'two_dobs', 'critical', person_id, NULL, NULL,
               'one person has ' || count(DISTINCT value) || ' different dates of birth: '
                   || string_agg(DISTINCT left(value, 7) || '-**', ', '),
               'probably two people merged by mistake: split them, or confirm one DOB is a typo'
        FROM ({PERSON_VALUES}) pv WHERE pii_type = 'dob'
        GROUP BY person_id HAVING count(DISTINCT value) > 1"""),

    ("two_ssns", f"""
        SELECT 'two_ssns', 'critical', person_id, NULL, NULL,
               'one person has ' || count(DISTINCT regexp_replace(value, '\\D', '', 'g'))
                   || ' different SSNs ending '
                   || string_agg(DISTINCT right(regexp_replace(value, '\\D', '', 'g'), 4), ', '),
               'probably two people merged by mistake: split them'
        FROM ({PERSON_VALUES}) pv WHERE pii_type = 'ssn'
        GROUP BY person_id HAVING count(DISTINCT regexp_replace(value, '\\D', '', 'g')) > 1"""),

    ("shared_ssn", f"""
        SELECT 'shared_ssn', 'critical', min(person_id), max(person_id), NULL,
               'SSN ending ' || right(digits, 4) || ' appears on ' || count(DISTINCT person_id) || ' people',
               'check whether these are the same person (missed merge) or a data-entry error'
        FROM (SELECT person_id, regexp_replace(value, '\\D', '', 'g') AS digits
              FROM ({PERSON_VALUES}) pv WHERE pii_type = 'ssn') s
        GROUP BY digits HAVING count(DISTINCT person_id) > 1"""),

    ("staff_email", f"""
        SELECT DISTINCT 'staff_email', 'warning', person_id, NULL, NULL,
               'affected person has a company email address (@' || %(domain)s || ')',
               'check whether this is a staff member who should not be in the exposure list'
        FROM ({PERSON_VALUES}) pv
        WHERE pii_type = 'email' AND lower(split_part(value, '@', 2)) = %(domain)s"""),

    ("empty_exposure", """
        SELECT 'empty_exposure', 'warning', person_id, NULL, NULL,
               full_name || ': exposure row with ' || doc_count || ' documents and '
                   || cardinality(exposed_types) || ' PII types',
               'check the links between this person, their mentions and their documents'
        FROM breach_exposure WHERE doc_count = 0 OR cardinality(exposed_types) = 0"""),

    ("unreadable_doc", """
        SELECT 'unreadable_doc', 'warning', NULL, NULL, id,
               'could not read ' || doc_path || ' (' || coalesce(note, 'no reason given') || ')',
               CASE WHEN position('password' IN lower(coalesce(note, ''))) > 0
                        THEN 'ask the file owner for the password, then re-parse this file'
                    WHEN position('empty' IN lower(coalesce(note, ''))) > 0
                        THEN 'confirm the file is really empty, then close as no exposure'
                    ELSE 'get an original or backup copy, then re-parse this file' END
        FROM breach_documents WHERE status = 'quarantined'"""),

    ("unlinked_findings", """
        SELECT 'unlinked_findings', 'warning', NULL, NULL, e.document_id,
               count(*) || ' ' || e.pii_type || ' finding(s) owned by "' || coalesce(e.owner_name, '?')
                   || '" are not linked to any person',
               'run the QA agent (--agent), or link it by hand'
        FROM breach_extractions e
        WHERE e.owner_role = 'affected_person'
          AND NOT EXISTS (SELECT 1 FROM breach_mention_values v WHERE v.extraction_id = e.id)
          AND NOT EXISTS (SELECT 1 FROM breach_qa_findings q                -- already handled by the agent
                          WHERE q.extraction_id = e.id AND q.found_by = 'agent')
        GROUP BY e.document_id, e.pii_type, e.owner_name"""),

    ("open_review", """
        SELECT 'open_review', 'info', person_id, other_person_id, NULL,
               'waiting for a human: ' || reason,
               'decide in the review queue'
        FROM breach_review_items WHERE status = 'open'"""),
]


def run_checks(conn):
    with conn.transaction():                       # delete + re-check together
        conn.execute("DELETE FROM breach_qa_findings WHERE found_by = 'code'")
        for _, sql in CHECKS:
            full = (f"{INSERT}\n"
                    "SELECT check_name, severity, person_id::bigint, other_person_id::bigint, "
                    "document_id::bigint, message, suggested_action, 'code'\n"
                    f"FROM ({sql}) AS found(check_name, severity, person_id, other_person_id, "
                    "document_id, message, suggested_action)")
            conn.execute(full, {"domain": ORG_EMAIL_DOMAIN} if "%(domain)s" in sql else None)

    print("\nQA findings (open):")
    rows = conn.execute(
        """SELECT severity, check_name, found_by, count(*) FROM breach_qa_findings WHERE status = 'open'
           GROUP BY 1, 2, 3
           ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, 2""").fetchall()
    for severity, check, by, n in rows:
        print(f"   {severity:9} {check:18} {by:6} {n}")
    if not rows:
        print("   none")

    print("\nCritical and warning details:")
    for severity, check, message, action in conn.execute(
            """SELECT severity, check_name, message, suggested_action FROM breach_qa_findings
               WHERE status = 'open' AND severity <> 'info' ORDER BY severity, check_name, id"""):
        print(f"   [{severity}] {check}: {message}\n       -> {action}")


# ═════════════════════════════ PART 2: THE QA AGENT ════════════════════════════
class GetFinding(BaseModel):
    """The finding: type, masked value, document, the owner as the detector wrote it, masked text around it."""
    finding_id: int


class PeopleInDocument(BaseModel):
    """People already identified in this document (names, masked DOB) and staff names seen in it."""
    document_id: int


class FindPersonByValue(BaseModel):
    """People who already have this exact value, or the owner's email address."""
    finding_id: int


class FindPersonByName(BaseModel):
    """People whose name fits this name (nicknames, initials, a last name alone, the name in an email)."""
    name: str


class SubmitLink(BaseModel):
    """Give the final answer. Call this exactly once."""
    decision: Literal["link", "staff", "nobody", "unsure"]
    person_id: int | None = Field(description="The person to link to (only for 'link', otherwise null).")
    confidence: float = Field(description="0.0 to 1.0")
    reason: str = Field(description="One or two sentences.")
    evidence: list[str] = Field(description="Short facts that support the answer.")


TOOLS = [
    Tool(GetFinding, "get_finding"),
    Tool(PeopleInDocument, "people_in_document"),
    Tool(FindPersonByValue, "find_person_by_value"),
    Tool(FindPersonByName, "find_person_by_name"),
    Tool(SubmitLink, "submit_link"),
]

SYSTEM_PROMPT = """You are a QA auditor in a data breach investigation.
Some findings (an SSN, email, phone, address, account...) were detected as personal data of an affected person,
but were not linked to any person record. Decide who each finding belongs to.

How to work:
- Start with get_finding: the finding, the owner as the detector wrote it ("owner_as_written", "owner_kind")
  and the text around it.
- people_in_document: the people already identified in the same document, and staff names seen there.
- find_person_by_value: people who already have this exact value, or the owner's email address.
- find_person_by_name: people whose name fits (nicknames count: Bill = William, Ben = Benjamin).

How to judge:
- A person already has this exact value -> "link" to them.
- A single first name ("Bill") usually comes from a greeting or signature: "link" only if exactly ONE person
  in this document fits that name. If it matches a staff name in the document -> "staff".
- An email address as the owner: the person who has that email, or whose name matches the name in it.
- The owner is a value (a number or an address), so the owner is unknown: "link" only if one person already has
  this value, or the document has exactly one person.
- Several people could fit -> "unsure". Never guess.
- "nobody" only if it is clearly not an individual's data (a business address, a company phone line).
- For "staff", "nobody" and "unsure", set person_id to null.
- You have at most 4 rounds of tool calls; do not repeat a call. Finish by calling submit_link exactly once."""


def run_tool(conn, name, args):
    if name == "get_finding":
        return get_finding(conn, args["finding_id"])
    if name == "people_in_document":
        return people_in_document(conn, args["document_id"])
    if name == "find_person_by_value":
        return find_person_by_value(conn, args["finding_id"])
    if name == "find_person_by_name":
        return find_person_by_name(conn, args["name"])
    return {"error": f"unknown tool {name}"}


def ask_agent(conn, llm, finding_id, conversation_id, verbose=False):
    """The agent loop with ONE tier (cheap or strong). Returns (SubmitLink or None, tool_calls)."""
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"Who does finding {finding_id} belong to?"}]
    already_called, calls = set(), 0
    for step in range(1, MAX_STEPS + 1):
        choice = "submit_link" if step == MAX_STEPS else "required"
        reply = llm.chat(messages, tools=TOOLS, tool_choice=choice, purpose="qa_link",
                         subject=f"finding {finding_id}", conversation_id=conversation_id)
        messages.append(assistant_message(reply))
        for call in reply.tool_calls:
            if call.name == "submit_link":
                answer = SubmitLink(**call.args)
                if verbose:
                    print(f"     [{llm.tier}] step {step}: submit_link -> {answer.decision} {answer.person_id} "
                          f"({answer.confidence:.2f})")
                return answer, calls
            key = (call.name, json.dumps(call.args, sort_keys=True))
            if key in already_called:
                result = {"note": "You already have this result above. Decide with what you have."}
            else:
                already_called.add(key)
                result = run_tool(conn, call.name, call.args)
                calls += 1
            if verbose:
                print(f"     [{llm.tier}] step {step}: {call.name}({call.args})")
            messages.append(tool_message(call.id, result))
        if step == MAX_STEPS - 1:
            messages.append({"role": "user", "content": "This is your last chance: submit your answer now."})
    return None, calls


# ── Applying the answer: the code checks the evidence before anything changes ──
def verify_link(cur, finding_id, person_id):
    """Returns (ok, why). The LLM's word alone is never enough to link a finding."""
    pii_type, value, owner, document_id, _ = finding_row(cur, finding_id)
    if person_id in people_with_value(cur, pii_type, value):
        return True, f"the person already has this {pii_type}"
    if pii_type in ("ssn", "dob"):
        cur.execute("""SELECT 1 FROM breach_mentions m JOIN breach_mention_values v ON v.mention_id = m.id
                       WHERE m.person_id = %s AND v.pii_type = %s LIMIT 1""", (person_id, pii_type))
        if cur.fetchone():
            return False, f"the person already has a different {pii_type}"
    if owner and "@" in owner and person_id in people_with_value(cur, "email", owner):
        return True, "the person has the owner's email address"
    in_doc = [p["person_id"] for p in people_in_document(cur, document_id)["people"]]
    if person_id in in_doc:
        if len(in_doc) == 1:
            return True, "the only person in this document"
        fitting = [p for p in in_doc if name_fits(owner, names_of(cur, p))]
        if fitting == [person_id]:
            return True, "the only person in this document whose name fits the owner name"
    return False, "no evidence the code can verify"


def verify_staff(cur, finding_id):
    """Returns (ok, why). 'Staff' is accepted only with evidence the code can check."""
    pii_type, value, owner, document_id, _ = finding_row(cur, finding_id)
    company = "@" + ORG_EMAIL_DOMAIN
    if pii_type == "email" and value.lower().endswith(company):
        return True, "company email address"
    if owner and owner.lower().endswith(company):
        return True, "the owner has a company email address"
    cur.execute("""SELECT DISTINCT owner_name FROM breach_extractions
                   WHERE document_id = %s AND owner_role = 'staff' AND owner_name IS NOT NULL""", (document_id,))
    staff_names = [r[0] for r in cur.fetchall()]
    if staff_names and name_fits(owner, staff_names):
        return True, "the owner name matches a staff member in this document"
    return False, "the owner does not match any staff member in this document"


def would_be_applied(cur, finding_id, answer):
    """The same rules apply_answer uses: True if this answer would close the finding without a human."""
    if answer is None:
        return False
    if answer.decision == "link" and answer.person_id and answer.confidence >= VERIFIED_OK:
        return verify_link(cur, finding_id, current_person(cur, answer.person_id))[0]
    if answer.decision == "staff" and answer.confidence >= CONFIDENT:
        return verify_staff(cur, finding_id)[0]
    return False                                       # nobody / unsure / low confidence


def can_escalate():
    """Only worth it when the strong tier is a different model and has an API key."""
    return strong.available() and strong.label != cheap.label


def ask_with_escalation(cur, finding_id, verbose):
    """Cheap first; if its answer would not be applied, strong looks ONCE.
    Returns (answer or None, tool_calls, tier that decided: 'cheap' / 'strong')."""
    conversation_id = f"qa-{uuid.uuid4().hex[:12]}"    # every request about this finding shares it
    answer, calls, tier = None, 0, "cheap"
    try:
        answer, calls = ask_agent(cur, cheap, finding_id, conversation_id, verbose)
    except Exception as e:                             # API error: strong may still answer
        print(f"   cheap agent error ({cheap.label}): {type(e).__name__}: {e}")

    if not would_be_applied(cur, finding_id, answer) and can_escalate():
        if verbose:
            print(f"     escalating to strong ({strong.label})")
        try:
            strong_answer, strong_calls = ask_agent(cur, strong, finding_id, conversation_id, verbose)
            calls += strong_calls
            if strong_answer is not None:
                answer, tier = strong_answer, "strong"
        except Exception as e:                         # keep the cheap answer (it goes to a human)
            print(f"   strong agent error ({strong.label}): {type(e).__name__}: {e}")
    return answer, calls, tier


def link_finding(cur, finding_id, person_id, reason):
    """Link the finding to the person: a mention in that document + the value. Returns False if unsafe."""
    pii_type, value, owner, document_id, _ = finding_row(cur, finding_id)
    name = clean_name(owner or "") or names_of(cur, person_id)[0]
    cur.execute("""SELECT person_id FROM breach_mentions
                   WHERE document_id = %s AND name = %s AND segment_id IS NULL""", (document_id, name))
    existing = cur.fetchone()
    if existing and existing[0] not in (None, person_id):
        return False                                   # that mention belongs to someone else: don't touch it
    mention_id = get_or_create_mention(cur, document_id, None, name)
    attach(cur, mention_id, person_id)
    cur.execute("""INSERT INTO breach_mention_values (mention_id, extraction_id, pii_type, value)
                   VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING""", (mention_id, finding_id, pii_type, value))
    log(cur, mention_id, person_id, None, "link_finding", "qa_agent", reason)
    return True


def record(cur, finding_id, person_id, message, action, status):
    """Save the agent's answer, so this finding is never asked again."""
    pii_type, _, _, document_id, _ = finding_row(cur, finding_id)
    cur.execute(
        """INSERT INTO breach_qa_findings (check_name, severity, person_id, document_id, extraction_id,
                                           message, suggested_action, found_by, status)
           VALUES ('unlinked_finding', %s, %s, %s, %s, %s, %s, 'agent', %s)""",
        ("info" if status == "resolved" else "warning", person_id, document_id, finding_id,
         f"{pii_type} finding: {message}", action, status))


def to_review(cur, finding_id, answer, why):
    """Human approval needed: a review item, the suggested person flagged, and an open QA row."""
    pii_type, _, _, document_id, _ = finding_row(cur, finding_id)
    person_id = answer.person_id if answer and answer.decision == "link" else None
    cur.execute(
        """INSERT INTO breach_review_items (item_type, person_id, other_person_id, suggested_by,
                                            suggestion, confidence, reason, evidence)
           VALUES ('link_finding', %s, NULL, 'qa_agent', %s, %s, %s, %s)""",
        (person_id, answer.decision if answer else "unsure", answer.confidence if answer else None,
         f"finding #{finding_id} ({pii_type}, document {document_id}): {why}", answer.evidence if answer else []))
    if person_id:
        flag_for_review(cur, person_id)
    record(cur, finding_id, person_id, why, "decide in the review queue", "open")
    return "review"


def apply_answer(cur, finding_id, answer, model_label=""):
    """Returns what was done: linked / staff / review."""
    if answer is None:
        return to_review(cur, finding_id, None, "agent did not reach an answer")
    summary = f"{model_label}{answer.decision} ({answer.confidence:.2f}): {answer.reason}"

    if answer.decision == "link" and answer.person_id and answer.confidence >= VERIFIED_OK:
        person_id = current_person(cur, answer.person_id)
        ok, why = verify_link(cur, finding_id, person_id)
        if ok and link_finding(cur, finding_id, person_id, f"{summary} | verified: {why}"):
            record(cur, finding_id, person_id, f"linked to person {person_id}: {answer.reason} (verified: {why})",
                   "none", "resolved")
            return "linked"
        return to_review(cur, finding_id, answer, f"agent suggested person {person_id} but the code could not "
                                                   f"verify it ({why}): {answer.reason}")

    if answer.decision == "staff" and answer.confidence >= CONFIDENT:
        ok, why = verify_staff(cur, finding_id)
        if ok:
            record(cur, finding_id, None, f"{summary} (verified: {why})", "none", "resolved")
            return "staff"
        return to_review(cur, finding_id, answer, f"agent said staff but the code could not verify it ({why}): "
                                                   f"{answer.reason}")

    if answer.decision == "nobody":                    # dropping data is never automatic: a human confirms
        return to_review(cur, finding_id, answer, f"agent says this is not an individual's data, "
                                                   f"a human must confirm: {summary}")

    return to_review(cur, finding_id, answer, f"agent not sure: {summary}")


PENDING_FINDINGS = """
    SELECT e.id, e.pii_type, e.owner_name FROM breach_extractions e
    WHERE e.owner_role = 'affected_person'
      AND NOT EXISTS (SELECT 1 FROM breach_mention_values v WHERE v.extraction_id = e.id)
      AND NOT EXISTS (SELECT 1 FROM breach_qa_findings q WHERE q.extraction_id = e.id AND q.found_by = 'agent')
    ORDER BY e.id
"""


def connect():
    return psycopg.connect(DB_URL, autocommit=True)


def run_agent(limit=None, verbose=False):
    """One unlinked finding at a time. The agent is asked OUTSIDE any transaction (its tools only read):
    an open transaction must never wait for an LLM, because Neon closes connections that sit idle inside one.
    Only the result is written, in one short transaction. A lost connection is reopened and the finding retried."""
    print(f"LLM: cheap = {cheap.label}, strong = {strong.label if can_escalate() else 'off'}")
    conn = connect()
    findings = conn.execute(PENDING_FINDINGS).fetchall()[:limit]
    print(f"QA agent: {len(findings)} unlinked findings\n")
    counts, tiers, tool_calls = Counter(), Counter(), 0
    for n, (finding_id, pii_type, owner) in enumerate(findings, start=1):
        for attempt in (1, 2):
            try:
                with conn.cursor() as cur:                                   # 1. ask (reads only, no transaction)
                    answer, calls, tier = ask_with_escalation(cur, finding_id, verbose)
                label = f"[{tier} {(strong if tier == 'strong' else cheap).label}] "
                with conn.transaction(), conn.cursor() as cur:               # 2. apply (short transaction)
                    outcome = apply_answer(cur, finding_id, answer, label)
                break
            except psycopg.OperationalError as e:
                if attempt == 2:
                    raise
                print(f"   database connection lost ({e.__class__.__name__}): reconnecting, retrying this finding")
                try:
                    conn.close()
                except Exception:
                    pass
                conn = connect()
        tool_calls += calls
        tiers[tier] += 1
        counts[outcome] += 1
        said = f"{answer.decision} {answer.person_id or ''} {answer.confidence:.2f}" if answer else "no answer"
        owner_shown = " ".join((owner or "?").split())          # keep multi-line owners on one line
        print(f"[{n}/{len(findings)}] finding {finding_id} ({pii_type}, owner '{owner_shown}'): "
              f"{said:20} by {tier:6} -> {outcome}")
    conn.close()
    print(f"\nAgent outcomes: {dict(counts)}   decided by: {dict(tiers)}   tool calls: {tool_calls}")
    if counts["linked"]:
        print("Findings were linked: rebuild the exposure table (python -m app.exposure.build_exposure)")


def main():
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    with connect() as conn:
        conn.execute(CREATE_TABLE)
    if "--agent" in sys.argv:
        run_agent(limit, "--verbose" in sys.argv)
    with connect() as conn:                                  # fresh connection for the checks
        run_checks(conn)
        
        
if __name__ == "__main__":
    main()