"""build_exposure.py — the EXPOSURE TABLE: one row per real person, saying which PII types of theirs
were exposed, in which documents, how risky that is, and whether a human still needs to look.

Built entirely inside Postgres with one INSERT ... SELECT ... GROUP BY (no person data pulled into Python),
so it scales with the database. Re-running is safe: the table is emptied and rebuilt in one transaction.

Tables:
    reads   breach_people, breach_mentions, breach_mention_values, breach_documents,
            breach_review_items, breach_extractions (for the "not linked to anyone" report)
    writes  breach_exposure

Run from the backend folder:
    python -m app.exposure.build_exposure
"""

import os

import psycopg
from dotenv import load_dotenv

load_dotenv()

DB_URL = (os.getenv("DATABASE_URL_DIRECT") or os.environ["DATABASE_URL"]).replace(
    "postgresql+psycopg://", "postgresql://")

# Same 12 names as detect_pii.FINDERS (and as the generator's exposed_* columns).
PII_TYPES = ["address", "credentials", "dob", "drivers_license", "email", "financial_account",
             "health_insurance", "medical", "passport", "payment_card", "phone", "ssn"]

# Risk rules: the first group that matches decides the level.
HIGH = ["ssn", "financial_account", "payment_card", "credentials", "passport", "drivers_license"]
MEDIUM = ["health_insurance", "medical", "dob"]


# ── 1. The table ─────────────────────────────────────────────────────────────
EXPOSED_COLUMNS = "".join(f"    exposed_{t:<18} BOOLEAN NOT NULL DEFAULT false,\n" for t in PII_TYPES)

CREATE_TABLE = f"""
CREATE TABLE IF NOT EXISTS breach_exposure (
    person_id      BIGINT PRIMARY KEY REFERENCES breach_people(id) ON DELETE CASCADE,
    full_name      TEXT NOT NULL,
    aliases        TEXT[] NOT NULL,            -- every name this person appeared under
    date_of_birth  TEXT,
{EXPOSED_COLUMNS}    exposed_types  TEXT[] NOT NULL,            -- the same, as one list: {{dob,email,ssn}}
    doc_count      INTEGER NOT NULL,
    document_ids   BIGINT[] NOT NULL,
    doc_paths      TEXT[] NOT NULL,
    risk_level     TEXT NOT NULL,              -- high / medium / low
    risk_reason    TEXT NOT NULL,
    needs_review   BOOLEAN NOT NULL,
    review_reason  TEXT,
    built_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS breach_exposure_risk_idx ON breach_exposure(risk_level);
"""


# ── 2. Build it: one query, all in the database ──────────────────────────────
EXPOSED_SELECT = ",\n           ".join(f"'{t}' = ANY(pp.types)" for t in PII_TYPES)

BUILD = f"""
INSERT INTO breach_exposure (
    person_id, full_name, aliases, date_of_birth,
    {", ".join(f"exposed_{t}" for t in PII_TYPES)},
    exposed_types, doc_count, document_ids, doc_paths,
    risk_level, risk_reason, needs_review, review_reason)
WITH facts AS (                       -- one row per (mention, value) of every current person
    SELECT p.id AS person_id, p.full_name, p.needs_review AS flagged,
           m.name, m.document_id, d.doc_path, v.pii_type, v.value
    FROM breach_people p
    JOIN breach_mentions m        ON m.person_id = p.id
    JOIN breach_documents d       ON d.id = m.document_id
    LEFT JOIN breach_mention_values v ON v.mention_id = m.id
    WHERE p.merged_into IS NULL
),
per_person AS (                       -- squash to one row per person
    SELECT person_id, full_name, bool_or(flagged) AS flagged,
           array_agg(DISTINCT name ORDER BY name)                                    AS aliases,
           array_agg(DISTINCT value ORDER BY value) FILTER (WHERE pii_type = 'dob')  AS dobs,
           coalesce(array_agg(DISTINCT pii_type ORDER BY pii_type)
                    FILTER (WHERE pii_type IS NOT NULL), '{{}}')                     AS types,
           count(DISTINCT document_id)                                               AS doc_count,
           array_agg(DISTINCT document_id ORDER BY document_id)                      AS document_ids,
           array_agg(DISTINCT doc_path ORDER BY doc_path)                            AS doc_paths
    FROM facts
    GROUP BY person_id, full_name
),
open_reviews AS (                     -- people that still have an open human-review item
    SELECT DISTINCT unnest(ARRAY[person_id, other_person_id]) AS person_id
    FROM breach_review_items WHERE status = 'open'
)
SELECT pp.person_id, pp.full_name, pp.aliases, pp.dobs[1],
       {EXPOSED_SELECT},
       pp.types, pp.doc_count, pp.document_ids, pp.doc_paths,
       CASE WHEN pp.types && %(high)s::text[]   THEN 'high'
            WHEN pp.types && %(medium)s::text[] THEN 'medium'
            ELSE 'low' END,
       CASE WHEN pp.types && %(high)s::text[]
                 THEN 'fraud-enabling identifiers: ' || array_to_string(
                      ARRAY(SELECT unnest(pp.types) INTERSECT SELECT unnest(%(high)s::text[]) ORDER BY 1), ', ')
            WHEN pp.types && %(medium)s::text[]
                 THEN 'health or birth-date data: ' || array_to_string(
                      ARRAY(SELECT unnest(pp.types) INTERSECT SELECT unnest(%(medium)s::text[]) ORDER BY 1), ', ')
            ELSE 'contact details only' END,
       pp.flagged OR o.person_id IS NOT NULL OR coalesce(cardinality(pp.dobs), 0) > 1,
       NULLIF(concat_ws('; ',
              CASE WHEN pp.flagged THEN 'flagged during entity resolution' END,
              CASE WHEN o.person_id IS NOT NULL THEN 'open human-review item' END,
              CASE WHEN coalesce(cardinality(pp.dobs), 0) > 1 THEN 'more than one DOB' END), '')
FROM per_person pp
LEFT JOIN open_reviews o ON o.person_id = pp.person_id
"""


# ── 3. Nothing silently dropped: findings that ended up with no person ───────
UNLINKED = """
    SELECT e.pii_type, coalesce(e.owner_role, 'none'), count(*)
    FROM breach_extractions e
    WHERE NOT EXISTS (SELECT 1 FROM breach_mention_values v WHERE v.extraction_id = e.id)
    GROUP BY 1, 2 ORDER BY 3 DESC
"""


def main():
    with psycopg.connect(DB_URL) as conn:
        with conn.transaction():                       # empty + rebuild together: never half a table
            conn.execute(CREATE_TABLE)
            conn.execute("DELETE FROM breach_exposure")
            conn.execute(BUILD, {"high": HIGH, "medium": MEDIUM})

        people = conn.execute("SELECT count(*) FROM breach_exposure").fetchone()[0]
        print(f"Exposure table: {people} people\n")

        print("Risk levels:")
        for level, n in conn.execute(
                "SELECT risk_level, count(*) FROM breach_exposure GROUP BY 1 ORDER BY 2 DESC"):
            print(f"   {level:8} {n}")

        review = conn.execute("SELECT count(*) FROM breach_exposure WHERE needs_review").fetchone()[0]
        print(f"\nNeeds human review: {review}")

        print("\nPeople exposed, per PII type:")
        counts = conn.execute(
            "SELECT " + ", ".join(f"count(*) FILTER (WHERE exposed_{t})" for t in PII_TYPES)
            + " FROM breach_exposure").fetchone()
        for t, n in zip(PII_TYPES, counts):
            print(f"   {t:18} {n}")

        print("\nFindings not linked to any person (staff is expected; anything else is worth a look):")
        for pii_type, role, n in conn.execute(UNLINKED):
            print(f"   {pii_type:18} {role:16} {n}")


if __name__ == "__main__":
    main()