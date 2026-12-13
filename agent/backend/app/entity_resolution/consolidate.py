"""consolidate.py — second pass of entity resolution: look at GROUPS of people, not pairs.

Matching one mention at a time cannot see that five "Samantha Kowalski" rows are one person:
each small fragment looks like "another person with the same name". Looking at the group settles it.

One test is used everywhere (the evidence test):
    merge  when the names fit AND (they share a detail  OR  nothing contradicts)
    review when the names fit but they have different contact details/IDs and share nothing
    never  when SSN or DOB differ (hard conflict -> review)

  A. Same full name
       one DOB or none in the group -> each row is tested against the main row (evidence test)
       two or more DOBs (a real shared name) -> a row without DOB joins one person only if it shares
                                                a detail with ONLY that one; otherwise a human decides
  B. Name variants (same-sounding last name: nickname, initial, typo)
       compatible people that do not contradict each other form one cluster -> evidence test, merge
       compatible people that contradict each other (two candidates) -> human review
  C. Different last name + compatible first name + same DOB / phone / email / address
       (possible marriage or name change) -> sent to the ER agent, which reads the context

Every decision is logged in breach_er_decisions with its reason.

Run from the backend folder, after match_people and before er_adjudicator:
    python -m app.entity_resolution.consolidate
"""

import os
import re
from collections import Counter

import psycopg
from dotenv import load_dotenv

from app.entity_resolution.match_people import (best_name_match, flag_for_review, log, merge_people,
                                                people_conflict, person_profile)
from app.entity_resolution.names import first_names_match, split_name

load_dotenv()

DB_URL = (os.getenv("DATABASE_URL_DIRECT") or os.environ["DATABASE_URL"]).replace(
    "postgresql+psycopg://", "postgresql://")

# Details that link or separate two rows (a person has one of each in practice). SSN/DOB: people_conflict.
DETAILS = ["ssn", "health_insurance", "email", "passport", "drivers_license", "financial_account",
           "payment_card", "phone", "address"]


# ── 1. The evidence test ─────────────────────────────────────────────────────
def value_key(pii_type, value):
    """Compare values by content, not formatting: '(357) 555-0100' == '357.555.0100'."""
    value = str(value or "").strip()
    if pii_type == "email":
        return value.lower()
    if pii_type in ("ssn", "phone", "payment_card", "financial_account"):
        return re.sub(r"\D", "", value)
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def evidence(p, q):
    """Returns (shared types, differing types) between two profiles."""
    shared, differ = [], []
    for t in DETAILS:
        a = {value_key(t, v) for v in p["values"].get(t, ())} - {""}
        b = {value_key(t, v) for v in q["values"].get(t, ())} - {""}
        if a and b:
            (shared if a & b else differ).append(t)
    return shared, differ


def contradicts(p, q):
    """True when two rows look like two different people."""
    shared, differ = evidence(p, q)
    return bool(people_conflict(p, q)) or (bool(differ) and not shared)


# ── 2. Small helpers ─────────────────────────────────────────────────────────
def is_current(cur, person_id):
    cur.execute("SELECT merged_into IS NULL FROM breach_people WHERE id = %s", (person_id,))
    row = cur.fetchone()
    return bool(row and row[0])


def doc_count(cur, person_id):
    cur.execute("SELECT count(DISTINCT document_id) FROM breach_mentions WHERE person_id = %s", (person_id,))
    return cur.fetchone()[0]


def kept_apart(cur, a, b):
    """Did the agent or a human already say these two are different people? (follows earlier merges)"""
    cur.execute(
        """SELECT 1 FROM breach_er_decisions d
           JOIN breach_people x ON x.id = d.person_id
           JOIN breach_people y ON y.id = d.other_person_id
           WHERE d.decision = 'keep_apart'
             AND ARRAY[coalesce(x.merged_into, x.id), coalesce(y.merged_into, y.id)] <@ ARRAY[%s, %s]::bigint[]
           LIMIT 1""", (a, b))
    return cur.fetchone() is not None


def send_to_review(cur, person_id, other_id, reason, evidence_list, item_type="merge"):
    """Human approval needed. If the same question is already waiting in the queue, don't ask it twice
    (re-running the pipeline must not fill the queue with copies)."""
    cur.execute(
        """SELECT 1 FROM breach_review_items
           WHERE status = 'open' AND item_type = %s
             AND ((person_id IS NOT DISTINCT FROM %s AND other_person_id IS NOT DISTINCT FROM %s)
               OR (person_id IS NOT DISTINCT FROM %s AND other_person_id IS NOT DISTINCT FROM %s))
           LIMIT 1""",
        (item_type, person_id, other_id, other_id, person_id))
    if cur.fetchone():
        return                                         # already waiting for a human
    cur.execute(
        """INSERT INTO breach_review_items (item_type, person_id, other_person_id, suggested_by,
                                            suggestion, confidence, reason, evidence)
           VALUES (%s, %s, %s, 'rule', 'unsure', NULL, %s, %s)""",
        (item_type, person_id, other_id, reason, evidence_list))
    flag_for_review(cur, *[p for p in (person_id, other_id) if p])
    log(cur, None, person_id, other_id, "review", "rule", reason)


def try_merge(cur, keep, drop, why, counts):
    """Merge `drop` into `keep` if the evidence test passes; otherwise send the pair to a human."""
    a, b = person_profile(cur, keep), person_profile(cur, drop)
    clash = people_conflict(a, b)
    shared, differ = evidence(a, b)
    if clash:
        send_to_review(cur, keep, drop, f"{why}, but different {', '.join(clash)}", [f"different {t}" for t in clash])
        counts["review"] += 1
    elif differ and not shared:
        send_to_review(cur, keep, drop, f"{why}, but different {', '.join(differ)} and nothing in common "
                                        f"(could be two people)", [f"different {t}" for t in differ])
        counts["review"] += 1
    elif kept_apart(cur, keep, drop):
        send_to_review(cur, keep, drop, f"{why}, but an earlier decision said keep apart", [why])
        counts["review"] += 1
    else:
        detail = f"shares {', '.join(shared)}" if shared else "nothing contradicts"
        merge_people(cur, keep, drop)
        log(cur, None, keep, drop, "merge_people", "rule", f"{why}; {detail}")
        counts["merged"] += 1


def biggest(cur, ids, profiles):
    """The row to keep: has a DOB first, then the most documents."""
    return max(ids, key=lambda i: (bool(profiles[i]["values"].get("dob")), doc_count(cur, i), -i))


# ── 3. Rule A: same full name ────────────────────────────────────────────────
SAME_NAME_GROUPS = """
    SELECT first_name, last_name, array_agg(id ORDER BY id)
    FROM breach_people
    WHERE merged_into IS NULL AND length(first_name) > 1          -- initials are rule B's job
    GROUP BY first_name, last_name HAVING count(*) > 1
"""


def same_name_group(cur, name, ids, counts, reviewed):
    profiles = {i: person_profile(cur, i) for i in ids}
    dobs = {d for p in profiles.values() for d in p["values"].get("dob", ())}

    if len(dobs) <= 1:                                   # maybe one person: test each row against the main one
        keep = biggest(cur, ids, profiles)
        for i in sorted(ids, key=lambda i: -doc_count(cur, i)):
            if i != keep:
                try_merge(cur, keep, i, f"same full name '{name}'", counts)
        return

    # A real shared name: several people, each with their own DOB.
    with_dob = [i for i in ids if profiles[i]["values"].get("dob")]
    for i in ids:
        if i in with_dob:
            continue
        linked = [(j, evidence(profiles[i], profiles[j])[0]) for j in with_dob]
        linked = [(j, s) for j, s in linked if s]
        if len(linked) == 1:
            j, shared = linked[0]
            try_merge(cur, j, i, f"same full name '{name}'; the only one of the {len(with_dob)} "
                                 f"people of this name it shares {', '.join(shared)} with", counts)
        else:
            send_to_review(cur, i, None,
                           f"'{name}' is shared by {len(with_dob)} people with different DOBs; "
                           f"nothing links this record to one of them",
                           [f"candidate person {j}" for j in with_dob], item_type="which_person")
            reviewed.add(i)
            counts["review"] += 1


# ── 4. Rule B: name variants (nickname, initial, typo) ───────────────────────
SOUND_BLOCKS = """
    SELECT last_name_sound, array_agg(id ORDER BY id)
    FROM breach_people WHERE merged_into IS NULL AND last_name_sound IS NOT NULL
    GROUP BY 1 HAVING count(*) > 1
"""


def names_fit(p, q):
    for name in p["names"]:
        reason = best_name_match(name, q["names"])
        if reason:
            return reason
    return None


def variant_block(cur, ids, counts, reviewed):
    # smallest rows first: fragments look for their "big" person, not the other way round
    for p_id in sorted(ids, key=lambda i: (doc_count(cur, i), i)):
        if p_id in reviewed or not is_current(cur, p_id):
            continue
        p = person_profile(cur, p_id)
        matches = []
        for q_id in ids:
            if q_id != p_id and is_current(cur, q_id):
                q = person_profile(cur, q_id)
                reason = names_fit(p, q)
                if reason and not people_conflict(p, q):
                    matches.append((q_id, q, reason))
        if not matches:
            continue

        # Several candidates are only a problem if they look like DIFFERENT people themselves.
        ambiguous = any(contradicts(a[1], b[1]) for k, a in enumerate(matches) for b in matches[k + 1:])
        if ambiguous:
            send_to_review(cur, p_id, None,
                           f"name fits {len(matches)} people who look different from each other",
                           [f"candidate person {q} ({r})" for q, _, r in matches], item_type="which_person")
            reviewed.add(p_id)
            counts["review"] += 1
            continue

        cluster = [p_id] + [q for q, _, _ in matches]
        keep = max(cluster, key=lambda i: (doc_count(cur, i), -i))
        for q_id, _, reason in matches + [(p_id, p, "variant")]:
            if q_id != keep and is_current(cur, q_id):
                try_merge(cur, keep, q_id, f"names fit ({reason})", counts)


# ── 5. Rule C: different last name, compatible first name, shared detail -> the agent ──
NAME_CHANGE = """
    WITH vals AS (
        SELECT DISTINCT m.person_id, v.pii_type, v.value
        FROM breach_mentions m
        JOIN breach_mention_values v ON v.mention_id = m.id
        JOIN breach_people p ON p.id = m.person_id
        WHERE p.merged_into IS NULL AND v.pii_type IN ('dob', 'email', 'phone', 'address')
    )
    SELECT a.person_id, b.person_id, array_agg(DISTINCT a.pii_type)
    FROM vals a
    JOIN vals b ON b.pii_type = a.pii_type AND b.value = a.value AND b.person_id > a.person_id
    JOIN breach_people pa ON pa.id = a.person_id
    JOIN breach_people pb ON pb.id = b.person_id
    WHERE pa.last_name <> pb.last_name
    GROUP BY 1, 2
"""


def first_names_fit(p, q):
    return any(first_names_match(split_name(x)[0], split_name(y)[0]) for x in p["names"] for y in q["names"])


# ── 6. Main ──────────────────────────────────────────────────────────────────
def main():
    counts, reviewed = Counter(), set()
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        before = conn.execute("SELECT count(*) FROM breach_people WHERE merged_into IS NULL").fetchone()[0]

        groups = conn.execute(SAME_NAME_GROUPS).fetchall()
        print(f"A. same full name: {len(groups)} groups")
        for first, last, ids in groups:
            with conn.transaction(), conn.cursor() as cur:          # one short transaction per group
                same_name_group(cur, f"{first} {last}".title(), ids, counts, reviewed)

        blocks = conn.execute(SOUND_BLOCKS).fetchall()
        print(f"B. name variants: {len(blocks)} last-name blocks")
        for _, ids in blocks:
            with conn.transaction(), conn.cursor() as cur:
                variant_block(cur, ids, counts, reviewed)

        pairs = conn.execute(NAME_CHANGE).fetchall()
        sent = 0
        for a, b, shared in pairs:
            with conn.transaction(), conn.cursor() as cur:
                pa, pb = person_profile(cur, a), person_profile(cur, b)
                if first_names_fit(pa, pb) and not people_conflict(pa, pb):
                    log(cur, None, a, b, "agent", "rule",
                        f"compatible first name, different last name, same {', '.join(shared)} "
                        f"(possible name change)")
                    sent += 1
        counts["to_agent"] += sent
        print(f"C. possible name changes: {sent} pairs -> agent")

        after = conn.execute("SELECT count(*) FROM breach_people WHERE merged_into IS NULL").fetchone()[0]

    print(f"\nOutcomes: {dict(counts)}")
    print(f"People: {before} -> {after}")


if __name__ == "__main__":
    main()