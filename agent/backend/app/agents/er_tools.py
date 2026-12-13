"""er_tools.py — the tools the ER adjudicator agent may call. Read-only: they never change the database.

Every value that leaves this file is MASKED, so full SSNs, account numbers or emails are never sent
to the LLM. Masking keeps just enough to compare two people (e.g. the last 4 digits).

    current_person(conn, person_id)      follow merged_into to the person who exists now
    get_person(conn, person_id)          names, masked values, documents of one person
    get_context(conn, person_id)         short masked text around each of the person's mentions
    compare_people(conn, a, b)           field-by-field: match / conflict / only one side has it
    find_similar_people(conn, name)      other people whose last name sounds the same (with DOB year-month)
"""

import re
from collections import defaultdict

# ── 1. Masking ───────────────────────────────────────────────────────────────
def mask_value(pii_type, value):
    """Keep only what is needed to compare: last 4 digits, email domain, DOB year+month, city/ZIP."""
    digits = re.sub(r"\D", "", value)
    if pii_type == "email" and "@" in value:
        user, domain = value.split("@", 1)
        return f"{user[:1]}***@{domain}"
    if pii_type == "dob":
        return value[:7] + "-**" if re.match(r"\d{4}-\d{2}-\d{2}", value) else "****"
    if pii_type == "address":
        tail = re.search(r"([A-Za-z .]+,?\s+[A-Z]{2},?\s+\d{5})\s*$", value)   # "ERIE PA 16582"
        return f"*** {tail.group(1).strip()}" if tail else "***"
    if len(digits) >= 4:
        return "***" + digits[-4:]
    return "***"


def mask_text(text):
    """Mask free text before the LLM sees it: emails and long numbers keep only a hint,
    dates keep year and month. Dates are set aside first so the number rule doesn't touch them."""
    dates = []

    def keep_date(masked):
        dates.append(masked)
        return f"\x00{len(dates) - 1}\x00"

    text = re.sub(r"\b(\d{4}-\d{2})-\d{2}\b", lambda m: keep_date(m.group(1) + "-**"), text)       # 1985-03-**
    text = re.sub(r"\b(\d{1,2})/\d{1,2}/(\d{4})\b", lambda m: keep_date(f"{m.group(1)}/**/{m.group(2)}"), text)
    text = re.sub(r"\b([\w.+-])[\w.+-]*@([\w-]+(?:\.[\w-]+)+)\b", r"\1***@\2", text)              # l***@example.com
    text = re.sub(r"\d[\d\-./ ]{4,}\d", lambda m: "***" + re.sub(r"\D", "", m.group(0))[-4:], text)   # ***1585
    return re.sub(r"\x00(\d+)\x00", lambda m: dates[int(m.group(1))], text)


# ── 2. Tools ─────────────────────────────────────────────────────────────────
def current_person(conn, person_id):
    """Follow merged_into: a person merged into someone else is now that someone else."""
    while True:
        row = conn.execute("SELECT merged_into FROM breach_people WHERE id = %s", (person_id,)).fetchone()
        if not row or row[0] is None:
            return person_id
        person_id = row[0]


def get_person(conn, person_id):
    """Names used, masked values by type, and the documents this person appears in."""
    person_id = current_person(conn, person_id)
    rows = conn.execute(
        """SELECT m.name, d.doc_path, v.pii_type, v.value
           FROM breach_mentions m
           JOIN breach_documents d ON d.id = m.document_id
           LEFT JOIN breach_mention_values v ON v.mention_id = m.id
           WHERE m.person_id = %s""", (person_id,)).fetchall()
    if not rows:
        return {"person_id": person_id, "error": "no such person"}
    names, docs, values = set(), set(), defaultdict(set)
    for name, doc_path, pii_type, value in rows:
        names.add(name)
        docs.add(doc_path)
        if pii_type:
            values[pii_type].add(mask_value(pii_type, value))
    return {"person_id": person_id, "names": sorted(names), "documents": sorted(docs),
            "values": {t: sorted(v) for t, v in sorted(values.items())}}


def get_context(conn, person_id, max_mentions=5, max_chars=300):
    """A short, masked piece of text around each mention: shows the person's role and setting
    (patient, employee, claimant, which clinic or department...)."""
    person_id = current_person(conn, person_id)
    mentions = conn.execute(
        """SELECT m.name, m.last_name, m.document_id, m.segment_id, d.doc_path
           FROM breach_mentions m JOIN breach_documents d ON d.id = m.document_id
           WHERE m.person_id = %s ORDER BY m.id LIMIT %s""", (person_id, max_mentions)).fetchall()
    out = []
    for name, last_name, document_id, segment_id, doc_path in mentions:
        if segment_id:                                           # table row: the row itself
            row = conn.execute("SELECT location, text FROM breach_segments WHERE id = %s", (segment_id,)).fetchone()
        else:                                                    # text: first segment that mentions the name
            row = conn.execute(
                """SELECT location, text FROM breach_segments
                   WHERE document_id = %s AND text ILIKE %s ORDER BY seq LIMIT 1""",
                (document_id, f"%{last_name or name}%")).fetchone()
        if row:
            location, text = row
            start = max(0, text.lower().find((last_name or name).lower()) - max_chars // 2)
            out.append({"document": doc_path, "location": location, "name_as_written": name,
                        "text": mask_text(text[start:start + max_chars])})
    return {"person_id": person_id, "contexts": out}


def _raw_values(conn, person_id):
    rows = conn.execute(
        """SELECT v.pii_type, v.value FROM breach_mentions m
           JOIN breach_mention_values v ON v.mention_id = m.id WHERE m.person_id = %s""", (person_id,)).fetchall()
    values = defaultdict(set)
    for pii_type, value in rows:
        values[pii_type].add(value)
    return values


def compare_people(conn, person_a, person_b):
    """Compare two people field by field, on the REAL values (the result only says match / conflict,
    so nothing sensitive is revealed). Much more reliable than letting the LLM compare masked lists.
        match          both have this type and share at least one value
        conflict       both have this type but share no value (e.g. two different DOBs)
        only A/only B  just one of them has this type: NOT a difference, just missing information"""
    a, b = current_person(conn, person_a), current_person(conn, person_b)
    va, vb = _raw_values(conn, a), _raw_values(conn, b)
    fields = {}
    for pii_type in sorted(set(va) | set(vb)):
        if pii_type in va and pii_type in vb:
            fields[pii_type] = "match" if va[pii_type] & vb[pii_type] else "conflict"
        else:
            fields[pii_type] = f"only person {a if pii_type in va else b}"
    return {"person_a": a, "person_b": b, "fields": fields,
            "summary": {"matches": [t for t, r in fields.items() if r == "match"],
                        "conflicts": [t for t, r in fields.items() if r == "conflict"]}}


def find_similar_people(conn, name, limit=10):
    """Other people whose last name sounds like this one: shows whether a name is shared by several people."""
    last = re.split(r"[\s,]+", name.strip())[-1] if "," not in name else name.split(",")[0]
    rows = conn.execute(
        """SELECT p.id, array_agg(DISTINCT m.name), count(DISTINCT m.document_id),
                  array_remove(array_agg(DISTINCT CASE WHEN v.pii_type = 'dob' THEN v.value END), NULL)
           FROM breach_people p
           JOIN breach_mentions m ON m.person_id = p.id
           LEFT JOIN breach_mention_values v ON v.mention_id = m.id
           WHERE p.merged_into IS NULL AND p.last_name_sound = soundex(%s)
           GROUP BY p.id ORDER BY p.id LIMIT %s""", (last.strip(" ."), limit)).fetchall()
    return {"name": name, "people": [{"person_id": pid, "names": sorted(names), "document_count": n,
                                      "dob": sorted(mask_value("dob", d) for d in dobs) or "unknown"}
                                     for pid, names, n, dobs in rows]}