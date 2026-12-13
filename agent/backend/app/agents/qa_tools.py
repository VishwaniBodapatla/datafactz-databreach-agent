"""qa_tools.py — read-only tools for the QA auditor agent: "who does this unlinked finding belong to?"

Every value that leaves this file is MASKED (same masking as the ER tools). They never change the database.

    get_finding(conn, finding_id)           the finding, its owner as written, masked text around it
    people_in_document(conn, document_id)   people already identified in the document + staff names
    find_person_by_value(conn, finding_id)  people who already have this exact value / the owner's email
    find_person_by_name(conn, name)         people whose name fits (nicknames, initials, last name only)

Helpers also used by the auditor's code checks:
    people_with_value, names_of, name_fits, finding_row
"""

import re

from app.agents.er_tools import mask_text, mask_value
from app.entity_resolution.names import first_names_match, names_compatible, normalize_dob, split_name

STREET = re.compile(r"\b(street|st|road|rd|avenue|ave|way|drive|lane|ln|place|court|ct|boulevard|blvd)\b", re.I)
DIGITS_TYPES = ("ssn", "phone", "payment_card", "financial_account")


# ── 1. Small helpers ─────────────────────────────────────────────────────────
def finding_row(conn, finding_id):
    """(pii_type, value, owner_name, document_id, segment_id). The value is normalized like match_people stores it."""
    row = conn.execute(
        """SELECT pii_type, coalesce(normalized_value, value), owner_name, document_id, segment_id
           FROM breach_extractions WHERE id = %s""", (finding_id,)).fetchone()
    if not row:
        return None
    pii_type, value, owner, document_id, segment_id = row
    return pii_type, normalize_dob(value) if pii_type == "dob" else value, owner, document_id, segment_id


def people_with_value(conn, pii_type, value):
    """Current people who already have this value (compared by content, not formatting)."""
    if pii_type == "email":
        cond = "lower(v.value) = lower(%s)"
    elif pii_type in DIGITS_TYPES:
        cond = "regexp_replace(v.value, '\\D', '', 'g') = regexp_replace(%s, '\\D', '', 'g')"
    else:
        cond = "regexp_replace(upper(v.value), '[^A-Z0-9]', '', 'g') = regexp_replace(upper(%s), '[^A-Z0-9]', '', 'g')"
    rows = conn.execute(
        f"""SELECT DISTINCT coalesce(p.merged_into, p.id)
            FROM breach_mention_values v
            JOIN breach_mentions m ON m.id = v.mention_id
            JOIN breach_people p ON p.id = m.person_id
            WHERE v.pii_type = %s AND {cond}""", (pii_type, value)).fetchall()
    return [r[0] for r in rows]


def names_of(conn, person_id):
    rows = conn.execute("SELECT DISTINCT name FROM breach_mentions WHERE person_id = %s", (person_id,)).fetchall()
    return sorted(r[0] for r in rows)


def email_name_hint(text):
    """'victoria.davis@example.org' -> 'victoria davis'"""
    local = text.split("@")[0]
    words = [w for w in re.split(r"[._\-\d]+", local) if len(w) > 1]
    return " ".join(words) or None


def name_fits(owner, names):
    """Could this owner name ('Bill', 'Lee', 'Tariq Lee', an email) be one of these names?"""
    if not owner:
        return False
    if "@" in owner:
        owner = email_name_hint(owner) or ""
    words = owner.split()
    if not words:
        return False
    if len(words) == 1:
        w = words[0].lower().strip(".,")
        return any(first_names_match(w, split_name(n)[0]) or w == split_name(n)[1] for n in names)
    return any(names_compatible(owner, n) for n in names)


def describe_owner(owner):
    owner = (owner or "").strip()
    if not owner:
        return {"owner_as_written": None, "owner_kind": "missing"}
    if "@" in owner:
        return {"owner_as_written": mask_text(owner), "owner_kind": "email address",
                "name_hint_from_email": email_name_hint(owner)}
    if STREET.search(owner):
        return {"owner_as_written": "[an address]", "owner_kind": "a value, not a name (owner unknown)"}
    if re.search(r"\d{3}", owner):
        return {"owner_as_written": mask_text(owner), "owner_kind": "a value, not a name (owner unknown)"}
    if len(owner.split()) == 1:
        return {"owner_as_written": owner, "owner_kind": "single name"}
    return {"owner_as_written": owner, "owner_kind": "full name"}


# ── 2. Tools ─────────────────────────────────────────────────────────────────
def get_finding(conn, finding_id, window=400):
    row = conn.execute(
        """SELECT e.pii_type, e.value, e.owner_name, e.owner_method, e.reason, e.document_id, d.doc_path, s.text
           FROM breach_extractions e
           JOIN breach_documents d ON d.id = e.document_id
           LEFT JOIN breach_segments s ON s.id = e.segment_id
           WHERE e.id = %s""", (finding_id,)).fetchone()
    if not row:
        return {"error": "no such finding"}
    pii_type, value, owner, method, reason, document_id, doc_path, text = row
    text = text or ""
    pos = text.find(value)
    start = max(0, pos - window // 2) if pos >= 0 else 0
    return {"finding_id": finding_id, "pii_type": pii_type, "value": mask_value(pii_type, value),
            "document_id": document_id, "document": doc_path, "how_owner_was_chosen": method,
            "detector_note": mask_text(reason or ""), **describe_owner(owner),
            "text_around_it": mask_text(text[start:start + window])}


def people_in_document(conn, document_id):
    rows = conn.execute(
        """SELECT coalesce(p.merged_into, p.id), array_agg(DISTINCT m.name),
                  array_remove(array_agg(DISTINCT CASE WHEN v.pii_type = 'dob' THEN v.value END), NULL)
           FROM breach_mentions m
           JOIN breach_people p ON p.id = m.person_id
           LEFT JOIN breach_mention_values v ON v.mention_id = m.id
           WHERE m.document_id = %s
           GROUP BY 1 ORDER BY 1""", (document_id,)).fetchall()
    staff = conn.execute(
        """SELECT DISTINCT owner_name FROM breach_extractions
           WHERE document_id = %s AND owner_role = 'staff' AND owner_name IS NOT NULL""", (document_id,)).fetchall()
    return {"document_id": document_id,
            "people": [{"person_id": pid, "names": sorted(names),
                        "dob": sorted(mask_value("dob", d) for d in dobs) or "unknown"}
                       for pid, names, dobs in rows],
            "staff_names": sorted(mask_text(s[0]) for s in staff)}


def find_person_by_value(conn, finding_id):
    row = finding_row(conn, finding_id)
    if not row:
        return {"error": "no such finding"}
    pii_type, value, owner, _, _ = row
    found = [{"person_id": pid, "names": names_of(conn, pid), "matched_on": f"same {pii_type}"}
             for pid in people_with_value(conn, pii_type, value)]
    if owner and "@" in owner:
        found += [{"person_id": pid, "names": names_of(conn, pid), "matched_on": "has the owner's email address"}
                  for pid in people_with_value(conn, "email", owner)]
    return {"finding_id": finding_id, "people": found or "nobody has this value yet"}


def find_person_by_name(conn, name, limit=10):
    """Full scan of current people: fine for thousands; at scale this would use an index on first_name."""
    rows = conn.execute(
        """SELECT p.id, array_agg(DISTINCT m.name), count(DISTINCT m.document_id)
           FROM breach_people p JOIN breach_mentions m ON m.person_id = p.id
           WHERE p.merged_into IS NULL GROUP BY p.id ORDER BY p.id""").fetchall()
    matches = [{"person_id": pid, "names": sorted(names), "document_count": n}
               for pid, names, n in rows if name_fits(name, names)]
    return {"name": name, "people": matches[:limit] or "no person fits this name"}