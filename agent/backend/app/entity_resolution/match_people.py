"""match_people.py — stage 3 (scalable): incremental entity resolution in the database.

Step 1  BUILD MENTIONS: turn NEW findings into mentions + values, batch by batch.
Step 2  MATCH PEOPLE:   each new mention is compared with a few CANDIDATE people (found with
                        indexed lookups), never with everyone. Then:
            shares a strong ID, names fit          -> attach (person gains the mention's values)
            shares a strong ID, last name changed  -> attach + flag "possible name change"
            exact same name + same DOB             -> attach
            fits two people                        -> merge the two people (if no conflict)
            shared ID but different DOB/SSN        -> own person + human review (conflicting evidence)
            shared ID but very different names     -> own person + human review
            names fit, nothing else proves it      -> own person + AI agent decides later
            different DOB/SSN, nothing shared      -> different people (shared-name trap)
            no candidate fits                      -> new person
        Every decision is saved with its reason in breach_er_decisions.

Tables:
    reads   breach_extractions
    writes  breach_mentions, breach_mention_values, breach_people, breach_er_decisions

Only NEW findings and NEW mentions are processed, so re-running is cheap,
and memory holds one batch at a time, never the whole dataset.

Run from the backend folder:
    python -m app.entity_resolution.match_people
"""

import os
from collections import defaultdict

import psycopg
from dotenv import load_dotenv

from app.entity_resolution.names import (clean_name, first_names_match, names_compatible,
                                         normalize_dob, similar, split_name)

load_dotenv()

DB_URL = (os.getenv("DATABASE_URL_DIRECT") or os.environ["DATABASE_URL"]).replace(
    "postgresql+psycopg://", "postgresql://")

BATCH_SIZE = 200          # small batches = short transactions (good for a remote database like Neon)

STRONG = ["ssn", "health_insurance", "email", "passport", "drivers_license", "financial_account", "payment_card"]
MEDIUM = ["dob", "phone", "address"]
MUST_AGREE = ["ssn", "dob"]          # a person has only one: two different values = two different people


# ═════════════════════════════ STEP 1: BUILD MENTIONS ══════════════════════════
NEW_FINDINGS = """
    SELECT e.id, e.document_id, e.segment_id, e.owner_name, e.owner_method, e.pii_type, e.normalized_value
    FROM breach_extractions e
    WHERE e.owner_role = 'affected_person' AND e.owner_name IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM breach_mention_values v WHERE v.extraction_id = e.id)
      AND e.id > %s
    ORDER BY e.id
    LIMIT %s
"""


def pages(conn, sql):
    """Read rows in pages of BATCH_SIZE, using "id > last id seen" (keyset paging).
    Each page is a short, separate query, so no transaction stays open while a page is being
    processed (the database would close a connection that sits idle inside a transaction)."""
    last_id = 0
    while True:
        rows = conn.execute(sql, (last_id, BATCH_SIZE)).fetchall()
        if not rows:
            break
        yield rows
        last_id = rows[-1][0]                          # the first column of every row is its id


def get_or_create_mention(cur, document_id, segment_id, name):
    """Insert the mention, or return the id of the existing one (same document, name and row)."""
    first, last, _ = split_name(name)
    cur.execute(
        """INSERT INTO breach_mentions (document_id, segment_id, name, first_name, last_name, last_name_sound)
           VALUES (%s, %s, %s, %s, %s, soundex(%s))
           ON CONFLICT ON CONSTRAINT breach_mentions_unique DO UPDATE SET name = EXCLUDED.name
           RETURNING id""",
        (document_id, segment_id, name, first, last, last))
    return cur.fetchone()[0]


def save_findings_batch(conn, rows):
    """Returns the number of values saved."""
    mention_ids, values = {}, []
    with conn.transaction(), conn.cursor() as cur:
        for extraction_id, document_id, segment_id, owner_name, method, pii_type, value in rows:
            name = clean_name(owner_name)
            if not name:
                continue
            row = segment_id if method == "name_column" else None    # table rows: one mention per row
            key = (document_id, name, row)
            if key not in mention_ids:
                mention_ids[key] = get_or_create_mention(cur, document_id, row, name)
            if pii_type == "dob":
                value = normalize_dob(value)
            values.append((mention_ids[key], extraction_id, pii_type, value))
        cur.executemany(
            """INSERT INTO breach_mention_values (mention_id, extraction_id, pii_type, value)
               VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING""", values)
    return len(values)


# ═════════════════════════════ STEP 2: MATCH PEOPLE ════════════════════════════

# ── 2a. Read a mention and a person ──────────────────────────────────────────
def mention_values(cur, mention_id):
    cur.execute("SELECT pii_type, value FROM breach_mention_values WHERE mention_id = %s", (mention_id,))
    values = defaultdict(set)
    for pii_type, value in cur.fetchall():
        values[pii_type].add(value)
    return values


def person_profile(cur, person_id):
    """Everything known about a person so far: all names used, and all values from all their mentions."""
    cur.execute(
        """SELECT m.name, v.pii_type, v.value
           FROM breach_mentions m LEFT JOIN breach_mention_values v ON v.mention_id = m.id
           WHERE m.person_id = %s""", (person_id,))
    names, values = set(), defaultdict(set)
    for name, pii_type, value in cur.fetchall():
        names.add(name)
        if pii_type:
            values[pii_type].add(value)
    return {"id": person_id, "names": names, "values": values}


# ── 2b. Find candidates with indexed lookups (never compare with everyone) ───
def find_candidates(cur, mention):
    """People who share a strong ID with the mention, or whose last name sounds the same."""
    candidates = set()
    strong_values = [(t, v) for t in STRONG for v in mention["values"].get(t, ())]
    for pii_type, value in strong_values:                         # uses index (pii_type, value)
        cur.execute(
            """SELECT DISTINCT m.person_id FROM breach_mention_values v
               JOIN breach_mentions m ON m.id = v.mention_id
               WHERE v.pii_type = %s AND v.value = %s AND m.person_id IS NOT NULL""", (pii_type, value))
        candidates.update(r[0] for r in cur.fetchall())
    if mention["last_name"]:                                       # uses index on last_name_sound
        cur.execute("""SELECT id FROM breach_people
                       WHERE last_name_sound = soundex(%s) AND merged_into IS NULL""", (mention["last_name"],))
        candidates.update(r[0] for r in cur.fetchall())
    return candidates


# ── 2c. The rules: mention vs one person ─────────────────────────────────────
ATTACH, ATTACH_FLAG, REVIEW, AGENT = "attach", "attach_flag", "review", "agent"


def best_name_match(name, person_names):
    """Compare the mention's name with every name the person has used; prefer an exact match."""
    reasons = [names_compatible(name, n) for n in person_names]
    reasons = [r for r in reasons if r]
    return "same name" if "same name" in reasons else (reasons[0] if reasons else None)


def classify(mention, person):
    """Returns (decision, reason, strength), or None when the person is not a match."""
    names = best_name_match(mention["name"], person["names"])
    mv, pv = mention["values"], person["values"]
    strong = [t for t in STRONG if mv.get(t, set()) & pv.get(t, set())]
    medium = [t for t in MEDIUM if mv.get(t, set()) & pv.get(t, set())]
    conflicts = [f"{t} {', '.join(sorted(pv[t]))} vs {', '.join(sorted(mv[t]))}"
                 for t in MUST_AGREE if mv.get(t) and pv.get(t) and not (mv[t] & pv[t])]

    if strong and conflicts:
        return REVIEW, f"conflicting evidence: same {', '.join(strong)} but different {'; '.join(conflicts)}", 0
    if strong:
        first_m, last_m, _ = split_name(mention["name"])
        if names:
            return ATTACH, f"same {', '.join(strong)}; names: {names}", len(strong)
        if any(first_names_match(first_m, split_name(n)[0]) for n in person["names"]):
            return ATTACH_FLAG, f"same {', '.join(strong)}; last name differs (possible name change)", len(strong)
        if not any(similar(f"{first_m} {last_m}", f"{split_name(n)[0]} {split_name(n)[1]}", 0.65)
                   for n in person["names"]):
            return REVIEW, f"same {', '.join(strong)} but very different names", 0
        return AGENT, f"same {', '.join(strong)}; names only partly similar", 0
    if conflicts or not names:
        return None                                    # different people (or unrelated)
    if names == "same name" and "dob" in medium:
        return ATTACH, "same name and same date of birth", 1
    return AGENT, f"names: {names}; shared: {', '.join(medium) or 'nothing'}", 0


# ── 2d. Write helpers ────────────────────────────────────────────────────────
def log(cur, mention_id, person_id, other_person_id, decision, decided_by, reason):
    cur.execute(
        """INSERT INTO breach_er_decisions (mention_id, person_id, other_person_id, decision, decided_by, reason)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (mention_id, person_id, other_person_id, decision, decided_by, reason))


def create_person(cur, mention):
    first, last, _ = split_name(mention["name"])
    cur.execute(
        """INSERT INTO breach_people (full_name, first_name, last_name, last_name_sound)
           VALUES (%s, %s, %s, soundex(%s)) RETURNING id""",
        (mention["name"], first, last, last))
    return cur.fetchone()[0]


def attach(cur, mention_id, person_id, status="resolved"):
    cur.execute("UPDATE breach_mentions SET person_id = %s, status = %s WHERE id = %s",
                (person_id, status, mention_id))
    cur.execute("UPDATE breach_people SET updated_at = now() WHERE id = %s", (person_id,))


def flag_for_review(cur, *person_ids):
    cur.execute("UPDATE breach_people SET needs_review = true WHERE id = ANY(%s)", (list(person_ids),))


def merge_people(cur, keep, drop):
    """Person `drop` turned out to be person `keep`: move all of drop's mentions to keep."""
    cur.execute("UPDATE breach_mentions SET person_id = %s WHERE person_id = %s", (keep, drop))
    cur.execute("UPDATE breach_people SET merged_into = %s WHERE id = %s OR merged_into = %s", (keep, drop, drop))


def people_conflict(a, b):
    return [t for t in MUST_AGREE if a["values"].get(t) and b["values"].get(t) and not (a["values"][t] & b["values"][t])]


# ── 2e. Match one mention ────────────────────────────────────────────────────
def match_mention(cur, mention_id, name, last_name):
    mention = {"id": mention_id, "name": name, "last_name": last_name, "values": mention_values(cur, mention_id)}
    results = []                                       # (decision, reason, strength, person)
    for person_id in find_candidates(cur, mention):
        person = person_profile(cur, person_id)
        verdict = classify(mention, person)
        if verdict:
            results.append((*verdict, person))

    matches = sorted([r for r in results if r[0] in (ATTACH, ATTACH_FLAG)], key=lambda r: -r[2])
    others = [r for r in results if r[0] in (REVIEW, AGENT)]

    if matches:
        decision, reason, _, person = matches[0]
        target = person["id"]
        # The mention fits more than one person: those people are the same, merge them (unless they conflict)
        for decision2, reason2, _, other in matches[1:]:
            clash = people_conflict(person, other)
            if clash:
                log(cur, mention_id, target, other["id"], REVIEW, "rule",
                    f"mention fits two people who have different {', '.join(clash)}")
                flag_for_review(cur, target, other["id"])
            else:
                merge_people(cur, target, other["id"])
                log(cur, mention_id, target, other["id"], "merge_people", "rule",
                    f"one mention fits both people ({reason}; {reason2})")
        attach(cur, mention_id, target)
        log(cur, mention_id, target, None, decision, "rule", reason)
        if decision == ATTACH_FLAG:
            flag_for_review(cur, target)
        return decision

    # No safe match: the mention becomes its own person (so no exposure is lost)
    target = create_person(cur, mention)
    status = "resolved"
    log(cur, mention_id, target, None, "new_person", "rule", "no existing person matches")
    for decision, reason, _, other in others:
        log(cur, mention_id, target, other["id"], decision, "rule", reason)
        if decision == REVIEW:
            flag_for_review(cur, target, other["id"])
            status = "review"
        elif status != "review":
            status = "agent"
    attach(cur, mention_id, target, status)
    return "new_person" if status == "resolved" else status


NEW_MENTIONS = """SELECT id, name, last_name FROM breach_mentions
                  WHERE status = 'new' AND id > %s ORDER BY id LIMIT %s"""


def match_mentions_batch(conn, rows):
    counts = defaultdict(int)
    with conn.transaction(), conn.cursor() as cur:     # one batch = one transaction;
        for mention_id, name, last_name in rows:        # later mentions see earlier ones (chaining)
            counts[match_mention(cur, mention_id, name, last_name)] += 1
    return counts


# ═════════════════════════════ MAIN ════════════════════════════════════════════
def main():
    with psycopg.connect(DB_URL, autocommit=True) as writer:
        print("Step 1: build mentions from new findings")
        total = 0
        for rows in pages(writer, NEW_FINDINGS):
            total += save_findings_batch(writer, rows)
        print(f"  {total} new values\n")

        print("Step 2: match new mentions to people")
        totals = defaultdict(int)
        for n, rows in enumerate(pages(writer, NEW_MENTIONS), start=1):
            for k, v in match_mentions_batch(writer, rows).items():
                totals[k] += v
            print(f"  batch {n}: {len(rows)} mentions")
        print(f"  outcomes: {dict(totals)}\n")

        def q(sql):
            return writer.execute(sql).fetchall()

        print("In the database:")
        for label, sql in [
                ("people (active)", "SELECT count(*) FROM breach_people WHERE merged_into IS NULL"),
                ("people needing review", "SELECT count(*) FROM breach_people WHERE merged_into IS NULL AND needs_review"),
                ("pairs for the AI agent", "SELECT count(*) FROM breach_er_decisions WHERE decision = 'agent'")]:
            print(f"  {label:24} {q(sql)[0][0]}")

        print("\nPeople with several name variants:")
        for names, docs in q("""SELECT array_agg(DISTINCT m.name ORDER BY m.name), count(DISTINCT m.document_id)
                                FROM breach_mentions m GROUP BY m.person_id
                                HAVING count(DISTINCT m.name) > 1 ORDER BY count(DISTINCT m.name) DESC LIMIT 8"""):
            print(f"  {names}  ({docs} documents)")

        print("\nExample explanations:")
        for decision, reason, n in q("""SELECT decision, reason, count(*) FROM breach_er_decisions
                                        WHERE decision <> 'new_person' GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 8"""):
            print(f"  {decision:12} x{n:<4} {reason}")


if __name__ == "__main__":
    main()