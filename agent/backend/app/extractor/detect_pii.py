"""detect_pii.py — stage 2: find PII in parsed segments and decide who it belongs to.

For one document:
    1. FIND    regex finds values in every segment (SSN, DOB, phone, email...)
    2. NAMES   spaCy finds the people mentioned; table rows use their name column
    3. OWNER   table row with a name column        -> that name
               one person, no staff signals         -> that person
               one person + staff signals / email   -> ask the LLM
               several people                       -> ask the LLM
               no name                              -> unknown (review)
       The LLM goes through the router (app/llm_router.py): the CHEAP model decides first;
       decisions below OWNER_CONFIDENT (or 'unknown', or missing) are asked again ONCE to the STRONG model.
    4. SAVE    every finding goes to breach_extractions, with its owner and how it was decided
               (owner_method: name_column / only_person / llm / llm_strong / needs_llm / no_name)

Run from the backend folder:
    python -m app.extractor.detect_pii                     all parsed documents not detected yet
    python -m app.extractor.detect_pii --limit 10          first 10 of those
    python -m app.extractor.detect_pii HR/Letters/x.pdf    one document (prints its findings)

Re-running is safe: a document's old findings are deleted before its new ones are saved.
"""

import os
import re
import sys

import psycopg
import spacy
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from app.llm_router import cheap, strong

load_dotenv()

DB_URL = (os.getenv("DATABASE_URL_DIRECT") or os.environ["DATABASE_URL"]).replace(
    "postgresql+psycopg://", "postgresql://")


# ── 1. Helpers ───────────────────────────────────────────────────────────────
def digits(text):
    return re.sub(r"\D", "", text)


def context_before(text, start, size=40):
    """The words just before a value, but only from the value's own table cell (cells are split by '|').
    Otherwise 'Patient DOB: 1964-04-02 | Service Date: 09/15/2023' would make the service date a DOB.
    Exception: in 'Field: Date of Birth | Value on file: 09-Jul-1997' the label sits in the cell before,
    so for a generic 'Value' cell the previous cell is included too."""
    cells = re.split(r"[|\n]", text[:start])
    context = cells[-1]
    if len(cells) > 1 and re.match(r"\s*(value|answer|entry)\b", context, re.IGNORECASE):
        context = cells[-2] + " " + context
    return context[-size:].lower()


def luhn_ok(number):
    """Credit card checksum: real card numbers pass it, random digits usually don't."""
    total, double = 0, False
    for d in reversed(number):
        n = int(d) * 2 if double else int(d)
        total += n - 9 if n > 9 else n
        double = not double
    return total % 10 == 0


# ── 2. FIND: one small function per PII type ─────────────────────────────────
# Each finder gets the segment text and returns a list of (value, normalized_value, start).

def find_ssn(text):
    found = []
    for m in re.finditer(r"\b(\d{3})([- ]?)(\d{2})\2(\d{4})\b", text):
        area, group, serial = m.group(1), m.group(3), m.group(4)
        before = context_before(text, m.start())
        if m.group(2) == "" and not re.search(r"ssn|social security", before):
            continue                                     # 9 plain digits only count with an SSN label
        if area in ("000", "666") or area.startswith("9") or group == "00" or serial == "0000":
            continue                                     # impossible SSNs
        if re.search(r"\b(po|order|invoice|ref|claim|account|acct|routing)\b", before[-15:]):
            continue                                     # "PO 242-58-9730" is an order number
        found.append((m.group(0), f"{area}-{group}-{serial}", m.start()))
    return found


def find_email(text):
    return [(m.group(0), m.group(0).lower(), m.start())
            for m in re.finditer(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b", text)]


def find_phone(text):
    return [(m.group(0).strip(), "".join(m.groups()), m.start())
            for m in re.finditer(r"(?<![\d-])(?:\+?1[ .-]?)?\(?(\d{3})\)?[ .-]?(\d{3})[ .-](\d{4})(?![\d-])", text)]


MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
DATE = (rf"\b(?:\d{{1,2}}/\d{{1,2}}/\d{{4}}|\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}-(?:{MONTHS})[a-z]*-\d{{4}}"
        rf"|(?:{MONTHS})[a-z]* \d{{1,2}},? \d{{4}})\b")


def find_dob(text):
    """A date only counts as a date of birth when a birth label is right before it."""
    return [(m.group(0), m.group(0), m.start())
            for m in re.finditer(DATE, text, re.IGNORECASE)
            if re.search(r"dob|date of birth|birth ?date|born", context_before(text, m.start()))]


def find_payment_card(text):
    found = []
    for m in re.finditer(r"\b(?:\d[ -]?){12,18}\d\b", text):
        number = digits(m.group(0))
        if 13 <= len(number) <= 19 and luhn_ok(number):
            found.append((m.group(0), number, m.start()))
    return found


def find_financial_account(text):
    return [(m.group(0), m.group(1), m.start())
            for m in re.finditer(r"\b(?:account|acct)\.?\s*(?:#|no\.?|number)?\s*:?\s*(\d{6,17})\b",
                                 text, re.IGNORECASE)]


def find_health_insurance(text):
    return [(m.group(1), m.group(1).upper(), m.start(1))
            for m in re.finditer(r"(?:member|subscriber|insurance|policy)[^|\n]{0,20}?\b([A-Z]{2,4}\d{6,12})\b",
                                 text, re.IGNORECASE)]


def find_drivers_license(text):
    return [(m.group(1), m.group(1).upper(), m.start(1))
            for m in re.finditer(r"driver'?s? licen[cs]e[^|\n]{0,20}?\b([A-Z]{2}-?[A-Z]?\d{6,9})\b",
                                 text, re.IGNORECASE)]


def find_passport(text):
    return [(m.group(1), m.group(1).upper(), m.start(1))
            for m in re.finditer(r"passport[^|\n]{0,20}?\b([A-Z0-9]{6,9})\b", text, re.IGNORECASE)
            if any(c.isdigit() for c in m.group(1))]


def find_medical(text):
    """Version 1: medical record numbers. Diagnoses in free text come later with the LLM."""
    return [(m.group(0), digits(m.group(0)), m.start())
            for m in re.finditer(r"\bMRN[:#\s]*\d{5,10}\b", text)]


STREET = r"(?:street|st|road|rd|avenue|ave|way|drive|dr|lane|ln|place|pl|boulevard|blvd|court|ct)"


def find_address(text):
    pattern = rf"\b\d{{1,6}} [A-Za-z0-9 .']{{2,40}}? {STREET}\b[^|]{{0,40}}?\b[A-Z]{{2}},? \d{{5}}\b"
    return [(m.group(0), " ".join(m.group(0).upper().split()), m.start())
            for m in re.finditer(pattern, text, re.IGNORECASE)]


def find_credentials(text):
    return [(m.group(0), m.group(1), m.start())
            for m in re.finditer(r"\b(?:password|passwd|pwd)\s*[:=]\s*(\S+)", text, re.IGNORECASE)]


FINDERS = {
    "ssn": find_ssn, "email": find_email, "phone": find_phone, "dob": find_dob,
    "payment_card": find_payment_card, "financial_account": find_financial_account,
    "health_insurance": find_health_insurance, "drivers_license": find_drivers_license,
    "passport": find_passport, "medical": find_medical, "address": find_address,
    "credentials": find_credentials,
}


def find_pii(text):
    """Run every finder on one segment. Returns [(pii_type, value, normalized, context)].
    If two finders match the same characters, the first one wins (e.g. SSN before phone)."""
    results, taken = [], []
    for pii_type, finder in FINDERS.items():
        for value, normalized, start in finder(text):
            span = (start, start + len(value))
            if any(span[0] < end and begin < span[1] for begin, end in taken):
                continue
            taken.append(span)
            results.append((pii_type, value, normalized, text[max(0, start - 40):start].strip()))
    return results


# ── 3. NAMES: who is mentioned in this document? ─────────────────────────────
NAME_HEADER = re.compile(r"name|employee|patient|member|customer|insured|subscriber|caller|requester|"
                         r"requestor|applicant|claimant|beneficiary|recipient", re.IGNORECASE)
NOT_A_NAME_HEADER = re.compile(r"id\b|number|no\b|email|phone|address|date|dob", re.IGNORECASE)

nlp = spacy.load("en_core_web_sm")


def row_name(headers, text):
    """Table rows: read the name straight from a name column ('patient_name: Victoria Fischer')."""
    if not headers:
        return None
    for header in headers:
        if NAME_HEADER.search(header) and not NOT_A_NAME_HEADER.search(header):
            m = re.search(rf"{re.escape(header)}: ([^|]+)", text)
            if m:
                return m.group(1).strip()
    return None


def person_names(texts):
    """spaCy: every PERSON name in the document. 'Benjamin' is dropped when 'Benjamin Brown' exists."""
    names = set()
    for doc in nlp.pipe(texts):
        for ent in doc.ents:
            if ent.label_ == "PERSON" and len(ent.text) > 2:
                names.add(" ".join(ent.text.split()))
    return {n for n in names
            if not any(n != other and set(n.lower().split()) < set(other.lower().split()) for other in names)}


# ── 3b. Staff signals: is the only name in the document maybe a staff member? ─
ORG_EMAIL_DOMAIN = os.getenv("ORG_EMAIL_DOMAIN", "northwind-meridian.example")
SIGNATURE_WORDS = re.compile(
    r"\b(regards|sincerely|thank you|thanks|best,|specialist|coordinator|manager|director|"
    r"representative|administrator|analyst|officer|department|hr\b|human resources)", re.IGNORECASE)


def has_staff_signals(doc_path, segments):
    """True when a single name might be a staff member, not the affected person:
    the document is an email, uses a company email address, or has a signature block."""
    if doc_path.lower().endswith(".eml"):
        return True
    text = "\n".join(t for _, _, _, _, t, _ in segments)
    return ORG_EMAIL_DOMAIN.lower() in text.lower() or bool(SIGNATURE_WORDS.search(text))


# ── 4. LLM: who owns each value, when a document mentions several people ─────
# The router decides which provider/model plays "cheap" and "strong" (.env: LLM_PROVIDER, LLM_*_MODEL).
OWNER_CONFIDENT = float(os.getenv("OWNER_CONFIDENT", "0.7"))   # below this, ask the strong model once


class OwnerDecision(BaseModel):
    finding: str = Field(description="The finding id exactly as given, e.g. F1.")
    owner: str | None = Field(description="The person's name exactly as written in the document, or null.")
    role: str = Field(description="One of: affected_person, staff, business, unknown.")
    confidence: float = Field(description="How sure you are, from 0.0 to 1.0.")
    reason: str = Field(description="One short sentence explaining the decision.")


class OwnerDecisions(BaseModel):
    """Submit exactly one owner decision for every finding."""
    decisions: list[OwnerDecision]


PROMPT = """You are reviewing a document from a data breach.
For each finding, decide who the value belongs to.

Roles:
- affected_person: the individual the document is about (patient, employee, customer, member).
- staff: an employee of the organization acting in their job (signature blocks, "contact me at").
- business: a company, office, clinic or vendor (main lines, office addresses).
- unknown: you cannot tell.

Rules:
- Use only names that appear in the document. Never invent a name.
- A value usually belongs to the nearest person it is written about, considering the order of segments.
- Return exactly one decision per finding.
- In "finding", copy the finding id exactly as given (e.g. F1, F2).
- Email threads are stored newest message first; quoted messages are older.
  A reply often contains the details that an earlier message asked for.
- If a value is clearly about someone who is not named, use owner null and role unknown.

DOCUMENT (segments in order):
{document}

PEOPLE MENTIONED: {names}

FINDINGS:
{findings}
"""


def clean_id(fid):
    """'1', 'f1', ' F1 ' -> 'F1'"""
    fid = fid.strip().upper()
    return fid if fid.startswith("F") else f"F{fid}"


def ask_llm_for_owners(llm, segments, findings, names, subject=None):
    """Ask ONE tier (cheap or strong) about these findings.
    findings: list of (finding_id, seq, pii_type, value). Returns {finding_id: OwnerDecision}."""
    document = "\n".join(f"[{seq}] {location}: {text}" for _, seq, location, _, text, _ in segments)
    finding_lines = "\n".join(f"{fid} (segment {seq}) {pii_type}: {value}" for fid, seq, pii_type, value in findings)
    prompt = PROMPT.format(document=document, names=", ".join(sorted(names)), findings=finding_lines)
    result, _ = llm.structured(prompt, OwnerDecisions, purpose="owner_assignment", subject=subject)
    return {clean_id(d.finding): d for d in result.decisions}


def is_weak(decision):
    """Not good enough to keep without a second opinion."""
    return decision is None or decision.role == "unknown" or decision.confidence < OWNER_CONFIDENT


def can_escalate():
    """Only worth it when the strong tier is a different model and has an API key."""
    return strong.available() and strong.label != cheap.label


def decide_owners(segments, unsure, names, subject):
    """Cheap first; weak or missing decisions are asked again ONCE to the strong model.
    Returns {finding_id: (OwnerDecision, method)} with method 'llm' (cheap) or 'llm_strong'."""
    results = {}
    try:
        for fid, d in ask_llm_for_owners(cheap, segments, unsure, names, subject).items():
            results[fid] = (d, "llm")
    except Exception as e:                                       # cheap failed: strong gets all of them
        print(f"   cheap LLM failed ({cheap.label}): {type(e).__name__}: {e}")

    weak = [f for f in unsure if is_weak(results.get(f[0], (None, None))[0])]
    if weak and can_escalate():
        try:
            for fid, d in ask_llm_for_owners(strong, segments, weak, names, subject).items():
                results[fid] = (d, "llm_strong")                 # the strong answer replaces the weak one
        except Exception as e:                                   # keep cheap's answers (still low confidence)
            print(f"   strong LLM failed ({strong.label}): {type(e).__name__}: {e}")
    return results


# ── 5. Read one document's segments ──────────────────────────────────────────
def get_segments(conn, document_id):
    """All segments of one document, in their original order."""
    return conn.execute(
        """SELECT id, seq, location, kind, text, headers FROM breach_segments
           WHERE document_id = %s ORDER BY seq""",
        (document_id,)).fetchall()


# ── 6. One document: find, decide owners, save ───────────────────────────────
def detect_document(conn, document_id, doc_path):
    segments = get_segments(conn, document_id)
    names = person_names([text for _, _, _, kind, text, _ in segments if kind != "table_row"])
    staff_signals = has_staff_signals(doc_path, segments)

    # 1. Find all values. Each finding is a small dict; the owner is filled in below.
    findings = []
    for segment_id, seq, location, kind, text, headers in segments:
        name_in_row = row_name(headers, text) if kind == "table_row" else None
        for pii_type, value, normalized, context in find_pii(text):
            f = {"fid": f"F{len(findings) + 1}", "segment_id": segment_id, "seq": seq,
                 "pii_type": pii_type, "value": value, "normalized": normalized, "context": context,
                 "owner": None, "role": None, "method": None, "confidence": None, "reason": None}
            if name_in_row:
                f.update(owner=name_in_row, role="affected_person", method="name_column", confidence=1.0)
            elif len(names) == 1 and not staff_signals:
                f.update(owner=next(iter(names)), role="affected_person", method="only_person", confidence=0.8)
            elif names:                                         # several people, or one + staff signals
                f.update(method="needs_llm")
            else:
                f.update(role="unknown", method="no_name")
            findings.append(f)

    # 2. LLM for the findings that need it: cheap first, strong for the weak ones (see decide_owners)
    unsure = [(f["fid"], f["seq"], f["pii_type"], f["value"]) for f in findings if f["method"] == "needs_llm"]
    if unsure:
        decisions = decide_owners(segments, unsure, names, subject=f"document {doc_path}")
        for f in findings:
            if f["fid"] in decisions:
                d, method = decisions[f["fid"]]
                f.update(owner=d.owner, role=d.role, method=method, confidence=d.confidence, reason=d.reason)
            # not in decisions = both tiers failed: it stays 'needs_llm' (visible, never silently dropped)

    # 3. Save: replace this document's old findings with the new ones
    with conn.transaction():
        conn.execute("DELETE FROM breach_extractions WHERE document_id = %s", (document_id,))
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO breach_extractions (document_id, segment_id, pii_type, value, normalized_value,
                       context, owner_name, owner_role, owner_method, confidence, reason)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                [(document_id, f["segment_id"], f["pii_type"], f["value"], f["normalized"], f["context"],
                  f["owner"], f["role"], f["method"], f["confidence"], f["reason"]) for f in findings])
    return findings


# ── 7. Main: one document, or all of them ────────────────────────────────────
def main():
    """python -m app.extractor.detect_pii                     all parsed documents not detected yet
       python -m app.extractor.detect_pii --limit 10          first 10 of those
       python -m app.extractor.detect_pii HR/Letters/x.pdf    just one (prints its findings)"""
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    if limit is not None:
        args = [a for a in args if a != str(limit)]

    print(f"LLM: cheap = {cheap.label}, strong = {strong.label if can_escalate() else 'off'}, "
          f"escalate below confidence {OWNER_CONFIDENT}")

    with psycopg.connect(DB_URL, autocommit=True) as conn:
        if args:
            documents = conn.execute("SELECT id, doc_path FROM breach_documents WHERE doc_path = %s",
                                     (args[0],)).fetchall()
        else:
            documents = conn.execute("""SELECT id, doc_path FROM breach_documents
                                        WHERE status = 'ok' AND detected_at IS NULL      -- only new documents
                                        ORDER BY id""").fetchall()[:limit]

        for n, (document_id, doc_path) in enumerate(documents, start=1):
            findings = detect_document(conn, document_id, doc_path)
            conn.execute("UPDATE breach_documents SET detected_at = now() WHERE id = %s", (document_id,))
            print(f"[{n}/{len(documents)}] {len(findings):4} findings  {doc_path}")
            if args:                                            # one document: show the details
                for f in findings:
                    print(f"      {f['pii_type']:18} {f['value']:42} -> {f['owner'] or '?'} "
                          f"({f['role']}, {f['method']}, {f['confidence']})")

        # Summary
        print("\nFindings by type:")
        for row in conn.execute("SELECT pii_type, count(*) FROM breach_extractions GROUP BY 1 ORDER BY 2 DESC"):
            print(f"  {row[0]:18} {row[1]}")
        print("\nOwner decided by / role:")
        for row in conn.execute("""SELECT owner_method, coalesce(owner_role, '-'), count(*) FROM breach_extractions
                                   GROUP BY 1, 2 ORDER BY 3 DESC"""):
            print(f"  {row[0]:12} {row[1]:16} {row[2]}")


if __name__ == "__main__":
    main()