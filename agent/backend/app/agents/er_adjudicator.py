"""er_adjudicator.py — the ER adjudicator AGENT: "are these two people the same person?"

It is used only for pairs the rules could not settle (decision = 'agent' in breach_er_decisions).
The agent is an LLM that works in a loop:
    1. it reads the question (two person ids),
    2. it DECIDES which tool to call (compare_people, get_person, get_context, find_similar_people),
    3. it reads the tool's (masked) answer, and repeats,
    4. until it calls submit_decision: same_person yes / no / unsure, confidence, reason, evidence.
It can only READ through its tools; it never changes the database.

The LLM comes from the router (app/llm_router.py; .env decides provider and models):
    the CHEAP model answers first; if its answer would go to a human anyway (unsure, low confidence,
    no answer), the STRONG model looks at the same pair ONCE, in a fresh conversation.

The code applies the final answer:
    yes, confidence >= 0.85                        -> re-check SSN/DOB conflicts, then merge
    yes, confidence >= 0.70 AND the code verifies a
         shared strong ID or DOB (no SSN/DOB conflict) -> merge
    no,  confidence >= 0.85                        -> keep them apart
    anything else                                  -> human review (breach_review_items), both people flagged
Every answer is logged in breach_er_decisions with decided_by = 'agent' (and which tier/model decided),
so a pair is never asked twice. Every LLM request is logged in breach_llm_calls (one conversation_id per pair).

Tables:
    reads   breach_er_decisions (open 'agent' pairs), people/mentions/values (through the tools)
    writes  breach_er_decisions, breach_people, breach_mentions (merges), breach_review_items

Run from the backend folder:
    python -m app.agents.er_adjudicator              all open pairs
    python -m app.agents.er_adjudicator --limit 5    first 5 (to test)
    python -m app.agents.er_adjudicator --verbose    also print every tool call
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

from app.agents.er_tools import compare_people, current_person, find_similar_people, get_context, get_person
from app.entity_resolution.match_people import flag_for_review, log, merge_people, people_conflict, person_profile
from app.llm_router import Tool, assistant_message, cheap, strong, tool_message

load_dotenv()

DB_URL = (os.getenv("DATABASE_URL_DIRECT") or os.environ["DATABASE_URL"]).replace(
    "postgresql+psycopg://", "postgresql://")
MAX_STEPS = 4                     # at most 4 rounds; on the last round the agent MUST submit its decision
CONFIDENT = 0.85                  # below this, the agent's answer goes to a human...
VERIFIED_OK = 0.70                # ...unless it is at least this AND the code verifies hard evidence
HARD_EVIDENCE = {"ssn", "health_insurance", "email", "passport", "drivers_license",
                 "financial_account", "payment_card", "dob"}


# ── 1. The tools, described for the LLM (Pydantic models = the arguments each tool takes) ──
class GetPerson(BaseModel):
    """Names, masked values (SSN last 4, DOB year-month, email domain, city/ZIP...) and documents of one person."""
    person_id: int


class GetContext(BaseModel):
    """Short masked text around each mention of one person: shows their role and setting
    (patient, employee, claimant, clinic, department...)."""
    person_id: int


class ComparePeople(BaseModel):
    """Field-by-field comparison of two people on their real values: match / conflict / only one side.
    Use this instead of comparing masked values yourself."""
    person_a: int
    person_b: int


class FindSimilarPeople(BaseModel):
    """Other people whose last name sounds like this name. Shows whether a name is shared by several people."""
    name: str


class SubmitDecision(BaseModel):
    """Give the final answer. Call this exactly once, when you have enough evidence (or none is available)."""
    same_person: Literal["yes", "no", "unsure"]
    confidence: float = Field(description="0.0 to 1.0")
    reason: str = Field(description="One or two sentences.")
    evidence: list[str] = Field(description="Short facts that support the answer.")


TOOLS = [
    Tool(GetPerson, "get_person"),
    Tool(GetContext, "get_context"),
    Tool(ComparePeople, "compare_people"),
    Tool(FindSimilarPeople, "find_similar_people"),
    Tool(SubmitDecision, "submit_decision"),
]

SYSTEM_PROMPT = """You are an entity-resolution analyst working on a data breach investigation.
Decide whether two person records describe the SAME real individual.

How to work:
- Start with compare_people: it compares the real values field by field (match / conflict / only one side).
  Trust it; do not compare masked values yourself.
- Use get_person and get_context to see names, documents and roles; find_similar_people to see whether
  other people share this name (and their DOBs).
- Text from scanned images (OCR) can be garbled; read it for what it can still tell you.

How to judge:
- A field that only ONE person has is missing information, NOT a difference.
- Appearing in different kinds of documents is NOT a difference: the same person can be an employee
  (payroll), a health-plan member (claims) and a customer (CRM) of the same organization.
- Names can differ for the same person: nicknames (Sammy/Samantha), initials (K. H.), typos (Tyalor),
  "Last, First" order, and a changed last name after marriage (maiden name).
- "conflict" on dob or ssn means different people -> answer "no".
- A "match" on any strong identifier (ssn, health_insurance, email, financial_account, passport,
  drivers_license, payment_card) or on dob, with no conflict, -> answer "yes".
- Exactly the same full name, no conflict at all, and find_similar_people shows no other person with this
  name who has a different DOB -> answer "yes" (confidence about 0.85).
- Several people share this exact name and nothing links this record to one of them -> "unsure".
- Name variants (initials, nicknames, typos) with nothing else in common -> "unsure".
- You have at most 4 rounds of tool calls; do not call the same tool twice with the same input.
- Finish by calling submit_decision exactly once."""


# ── 2. Run one tool call ─────────────────────────────────────────────────────
def run_tool(conn, name, args):
    if name == "get_person":
        return get_person(conn, args["person_id"])
    if name == "get_context":
        return get_context(conn, args["person_id"])
    if name == "compare_people":
        return compare_people(conn, args["person_a"], args["person_b"])
    if name == "find_similar_people":
        return find_similar_people(conn, args["name"])
    return {"error": f"unknown tool {name}"}


# ── 3. The agent loop for one pair (with ONE tier: cheap or strong) ──────────
def adjudicate(conn, llm, person_a, person_b, reason_from_rules, conversation_id, verbose=True):
    """Returns (SubmitDecision or None, number_of_tool_calls)."""
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Are person {person_a} and person {person_b} the same individual? "
                                    f"The matching rules could not decide: {reason_from_rules}."},
    ]
    already_called = set()                     # (tool, arguments) the agent has already used
    tool_calls_made = 0
    for step in range(1, MAX_STEPS + 1):
        # Normally the agent picks any tool; on the last round it may only submit its decision.
        choice = "submit_decision" if step == MAX_STEPS else "required"
        reply = llm.chat(messages, tools=TOOLS, tool_choice=choice, purpose="er_adjudication",
                         subject=f"person {person_a} vs {person_b}", conversation_id=conversation_id)
        # keep the agent's own message in the conversation, so it remembers which tools it called
        messages.append(assistant_message(reply))

        for call in reply.tool_calls:
            if call.name == "submit_decision":
                decision = SubmitDecision(**call.args)
                if verbose:
                    print(f"  [{llm.tier}] step {step}: submit_decision -> "
                          f"{decision.same_person} ({decision.confidence:.2f})")
                return decision, tool_calls_made

            key = (call.name, json.dumps(call.args, sort_keys=True))
            if key in already_called:                          # no repeats: point it back to what it has
                result = {"note": "You already have this result above. Decide with what you have."}
            else:
                already_called.add(key)
                result = run_tool(conn, call.name, call.args)
                tool_calls_made += 1
            if verbose:
                print(f"  [{llm.tier}] step {step}: {call.name}({call.args})" + ("  [repeat]" if "note" in result else ""))
            messages.append(tool_message(call.id, result))

        if step == MAX_STEPS - 1:
            messages.append({"role": "user", "content": "This is your last chance: submit your decision now."})

    return None, tool_calls_made          # never decided -> treated as unsure (human review)


# ── 4. Cheap first, strong for the answers that would go to a human anyway ───
def can_escalate():
    """Only worth it when the strong tier is a different model and has an API key."""
    return strong.available() and strong.label != cheap.label


def verified_match(cur, a, b):
    """Code check, not LLM: they share a strong ID or DOB, and SSN/DOB do not conflict."""
    summary = compare_people(cur, a, b)["summary"]
    return bool(set(summary["matches"]) & HARD_EVIDENCE) and not set(summary["conflicts"]) & {"ssn", "dob"}


def would_be_applied(cur, a, b, decision):
    """The same rules apply_decision uses: True if this answer would be acted on without a human."""
    if decision is None:
        return False
    if decision.same_person == "yes":
        return decision.confidence >= CONFIDENT or (decision.confidence >= VERIFIED_OK and verified_match(cur, a, b))
    if decision.same_person == "no":
        return decision.confidence >= CONFIDENT
    return False                                       # unsure


def ask_with_escalation(conn, cur, a, b, rule_reason, verbose):
    """Returns (decision or None, tool_calls, tier that decided: 'cheap' / 'strong')."""
    conversation_id = f"er-{uuid.uuid4().hex[:12]}"   # every request about this pair shares it
    decision, calls, tier = None, 0, "cheap"
    try:
        decision, calls = adjudicate(conn, cheap, a, b, rule_reason, conversation_id, verbose)
    except Exception as e:                             # API error: strong may still answer
        print(f"   cheap agent error ({cheap.label}): {type(e).__name__}: {e}")

    if not would_be_applied(cur, a, b, decision) and can_escalate():
        if verbose:
            print(f"  escalating to strong ({strong.label})")
        try:
            strong_decision, strong_calls = adjudicate(conn, strong, a, b, rule_reason, conversation_id, verbose)
            calls += strong_calls
            if strong_decision is not None:
                decision, tier = strong_decision, "strong"
        except Exception as e:                         # keep the cheap answer (it goes to a human)
            print(f"   strong agent error ({strong.label}): {type(e).__name__}: {e}")
    return decision, calls, tier


# ── 5. Apply the agent's answer ──────────────────────────────────────────────
PENDING_PAIRS = """
    SELECT d.person_id, d.other_person_id, d.reason
    FROM breach_er_decisions d
    WHERE d.decision = 'agent' AND d.decided_by = 'rule'
      AND NOT EXISTS (SELECT 1 FROM breach_er_decisions x                 -- not answered by the agent yet
                      WHERE x.decided_by = 'agent'
                        AND x.person_id = d.person_id AND x.other_person_id = d.other_person_id)
    ORDER BY d.id
"""


def send_to_review(cur, a, b, decision, reason):
    """Human approval needed: save the agent's suggestion and flag both people."""
    cur.execute(
        """INSERT INTO breach_review_items (item_type, person_id, other_person_id, suggested_by,
                                            suggestion, confidence, reason, evidence)
           VALUES ('merge', %s, %s, 'agent', %s, %s, %s, %s)""",
        (a, b, decision.same_person if decision else "unsure",
         decision.confidence if decision else None, reason, decision.evidence if decision else []))
    flag_for_review(cur, a, b)


def apply_decision(cur, original_a, original_b, a, b, decision, model_label=""):
    """Returns what was done: merged / kept_apart / review."""
    if decision is None:
        send_to_review(cur, a, b, None, "agent did not reach a decision")
        log(cur, None, original_a, original_b, "review", "agent", "agent did not reach a decision")
        return "review"

    summary = f"{model_label}{decision.same_person} ({decision.confidence:.2f}): {decision.reason}"
    confident_yes = decision.confidence >= CONFIDENT or (
        decision.confidence >= VERIFIED_OK and verified_match(cur, a, b))
    if decision.same_person == "yes" and confident_yes:
        clash = people_conflict(person_profile(cur, a), person_profile(cur, b))
        if clash:                                     # the agent can never overrule a hard conflict
            reason = f"agent said {summary} but the two people have different {', '.join(clash)}"
            send_to_review(cur, a, b, decision, reason)
            log(cur, None, original_a, original_b, "review", "agent", reason)
            return "review"
        merge_people(cur, a, b)
        log(cur, None, original_a, original_b, "merge_people", "agent", summary)
        return "merged"

    if decision.same_person == "no" and decision.confidence >= CONFIDENT:
        log(cur, None, original_a, original_b, "keep_apart", "agent", summary)
        return "kept_apart"

    send_to_review(cur, a, b, decision, f"agent not confident: {summary}")
    log(cur, None, original_a, original_b, "review", "agent", f"agent not confident: {summary}")
    return "review"


# ── 6. Main: every open pair ─────────────────────────────────────────────────
def connect():
    return psycopg.connect(DB_URL, autocommit=True)


def main():
    """One open pair at a time. The agent is asked OUTSIDE any transaction (its tools only read); only the
    decision is written, in one short transaction. A lost connection is reopened and the pair retried."""
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    verbose = "--verbose" in sys.argv
    counts, tiers, tool_calls, asked = Counter(), Counter(), 0, set()
    print(f"LLM: cheap = {cheap.label}, strong = {strong.label if can_escalate() else 'off'}")

    conn = connect()
    people_before = conn.execute("SELECT count(*) FROM breach_people WHERE merged_into IS NULL").fetchone()[0]
    pairs = conn.execute(PENDING_PAIRS).fetchall()[:limit]
    print(f"{len(pairs)} open pairs for the agent\n")

    for n, (original_a, original_b, rule_reason) in enumerate(pairs, start=1):
        for attempt in (1, 2):
            try:
                a, b = current_person(conn, original_a), current_person(conn, original_b)
                if a == b or (min(a, b), max(a, b)) in asked:
                    # already joined by an earlier merge, or this pair of people was just asked
                    with conn.transaction(), conn.cursor() as cur:
                        log(cur, None, original_a, original_b, "skipped", "agent",
                            "already the same person" if a == b else "same pair of people already asked")
                    outcome, decision, tier = "skipped", None, None
                    break
                with conn.cursor() as cur:                                   # 1. ask (reads only)
                    decision, calls, tier = ask_with_escalation(conn, cur, a, b, rule_reason, verbose)
                label = f"[{tier} {(strong if tier == 'strong' else cheap).label}] "
                with conn.transaction(), conn.cursor() as cur:               # 2. apply (short transaction)
                    outcome = apply_decision(cur, original_a, original_b, a, b, decision, label)
                asked.add((min(a, b), max(a, b)))
                tool_calls += calls
                tiers[tier] += 1
                break
            except psycopg.OperationalError as e:
                if attempt == 2:
                    raise
                print(f"   database connection lost ({e.__class__.__name__}): reconnecting, retrying this pair")
                try:
                    conn.close()
                except Exception:
                    pass
                conn = connect()
        counts[outcome] += 1
        if outcome != "skipped":
            answer = f"{decision.same_person} {decision.confidence:.2f}" if decision else "no answer"
            print(f"[{n}/{len(pairs)}] person {a} vs {b}: {answer:12} by {tier:6} -> {outcome}")

    people_after = conn.execute("SELECT count(*) FROM breach_people WHERE merged_into IS NULL").fetchone()[0]
    open_reviews = conn.execute("SELECT count(*) FROM breach_review_items WHERE status = 'open'").fetchone()[0]
    conn.close()

    print(f"\nOutcomes: {dict(counts)}")
    print(f"Decided by: {dict(tiers)}   (strong = escalated)")
    print(f"Tool calls: {tool_calls}")
    print(f"People: {people_before} -> {people_after}")
    print(f"Open human reviews: {open_reviews}")
    
    
    
if __name__ == "__main__":
    main()