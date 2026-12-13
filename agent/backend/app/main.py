"""main.py — the website's API (FastAPI). The React frontend calls these endpoints.

Read:
    GET  /api/health                  API + database up?
    GET  /api/summary                 everything the dashboard shows
    GET  /api/exposure                the exposure table (filters: search, risk, review)
    GET  /api/people/{id}             one person: exposure, masked values, documents, decision trail
    GET  /api/reviews                 the human review queue
    GET  /api/runs                    pipeline runs with their steps
    GET  /api/qa                      QA findings
Change:
    POST /api/reviews/{id}/decide     a human decision: approve / reject (+ person_id)
    POST /api/runs                    start the pipeline (orchestrator) in the background

Rules:
    every value and every free-text reason leaving the API is MASKED: no full SSN ever reaches a browser
    each request opens a short database connection and closes it (Neon closes idle connections)
    a human decision is logged with decided_by = 'human', and the exposure table is rebuilt at once

Run from the backend folder:
    uvicorn app.main:app --reload
Then open http://127.0.0.1:8000/docs to try every endpoint in the browser.
"""

import os
import re
import subprocess
import sys
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import psycopg
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from psycopg.rows import dict_row
from pydantic import BaseModel

from app.agents.er_tools import current_person, mask_text, mask_value
from app.agents.qa_auditor import link_finding
from app.agents.qa_tools import get_finding
from app.entity_resolution.match_people import log, merge_people
from app.exposure.build_exposure import BUILD as BUILD_EXPOSURE, HIGH, MEDIUM

load_dotenv()

DB_URL = (os.getenv("DATABASE_URL_DIRECT") or os.environ["DATABASE_URL"]).replace(
    "postgresql+psycopg://", "postgresql://")
BACKEND = Path(__file__).resolve().parents[1]

PII_TYPES = ["address", "credentials", "dob", "drivers_license", "email", "financial_account",
             "health_insurance", "medical", "passport", "payment_card", "phone", "ssn"]

# Columns the review queue needs to remember a human's decision (added once, safe to repeat).
SETUP = """
ALTER TABLE breach_review_items ADD COLUMN IF NOT EXISTS decided_at    TIMESTAMPTZ;
ALTER TABLE breach_review_items ADD COLUMN IF NOT EXISTS decision      TEXT;
ALTER TABLE breach_review_items ADD COLUMN IF NOT EXISTS decision_note TEXT;
"""


@asynccontextmanager
async def lifespan(_app):
    with connect() as conn:
        conn.execute(SETUP)
    yield


app = FastAPI(title="Breach Analytics API", lifespan=lifespan)

# The React dev server (Vite) runs on port 5173: allow it to call this API.
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])


# ── Database helpers ─────────────────────────────────────────────────────────
def connect():
    return psycopg.connect(DB_URL, autocommit=True)


def dicts(conn, sql, params=None):
    """Run a query on an open connection, return a list of dicts (column name -> value)."""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(sql, params).fetchall()


def rows(sql, params=None):
    with connect() as conn:
        return dicts(conn, sql, params)


def one(sql, params=None):
    result = rows(sql, params)
    return result[0] if result else None


def masked(text):
    return mask_text(text) if text else text


# ═════════════════════════════ READ ════════════════════════════════════════════
@app.get("/api/health")
def health():
    """Is the API up, and does the database answer?"""
    return {"api": "ok", "database": "ok" if one("SELECT 1 AS ok") else "down"}


@app.get("/api/summary")
def summary():
    """Everything the dashboard shows, in one call."""
    documents = one("""SELECT count(*) AS total,
                              count(*) FILTER (WHERE status = 'quarantined') AS unreadable,
                              count(*) FILTER (WHERE parent_id IS NOT NULL)  AS attachments
                       FROM breach_documents""")
    people = one("""SELECT count(*) AS total,
                           count(*) FILTER (WHERE risk_level = 'high')   AS high,
                           count(*) FILTER (WHERE risk_level = 'medium') AS medium,
                           count(*) FILTER (WHERE risk_level = 'low')    AS low,
                           count(*) FILTER (WHERE needs_review)          AS needs_review
                    FROM breach_exposure""")
    by_type = one("SELECT " + ", ".join(f"count(*) FILTER (WHERE exposed_{t}) AS {t}" for t in PII_TYPES)
                  + " FROM breach_exposure")
    reviews = rows("""SELECT item_type, count(*) AS count FROM breach_review_items
                      WHERE status = 'open' GROUP BY 1 ORDER BY 2 DESC""")
    qa = rows("""SELECT severity, count(*) AS count FROM breach_qa_findings
                 WHERE status = 'open' GROUP BY 1""")
    last_run = one("""SELECT id, status, started_at, finished_at, failed_step
                      FROM breach_runs ORDER BY id DESC LIMIT 1""")
    return {
        "documents": documents,
        "people": people,
        "exposed_by_type": by_type,
        "open_reviews": {"total": sum(r["count"] for r in reviews), "by_type": reviews},
        "qa_open": {r["severity"]: r["count"] for r in qa},
        "last_run": last_run,
    }


@app.get("/api/exposure")
def exposure(search: str | None = None, risk: str | None = None, review: bool | None = None):
    """The exposure table: one row per person. Filters: name search, risk level, needs review."""
    where, params = [], {}
    if search:
        where.append("(full_name ILIKE %(search)s OR array_to_string(aliases, ' ') ILIKE %(search)s)")
        params["search"] = f"%{search}%"
    if risk:
        where.append("risk_level = %(risk)s")
        params["risk"] = risk
    if review is not None:
        where.append("needs_review = %(review)s")
        params["review"] = review
    sql = f"""SELECT person_id, full_name, aliases, date_of_birth, exposed_types, doc_count,
                     risk_level, risk_reason, needs_review, review_reason
              FROM breach_exposure
              {"WHERE " + " AND ".join(where) if where else ""}
              ORDER BY CASE risk_level WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, full_name"""
    result = rows(sql, params)
    for r in result:
        r["date_of_birth"] = mask_value("dob", r["date_of_birth"]) if r["date_of_birth"] else None
    return result


@app.get("/api/people/{person_id}")
def person(person_id: int):
    """Everything about one person: exposure, masked values, documents, and WHY records were joined."""
    current = one("SELECT id, merged_into FROM breach_people WHERE id = %s", (person_id,))
    if not current:
        raise HTTPException(404, "no such person")
    if current["merged_into"]:                         # merged into someone else: send the browser there
        return {"merged_into": current["merged_into"]}

    exposure_row = one("SELECT * FROM breach_exposure WHERE person_id = %s", (person_id,))
    if exposure_row and exposure_row["date_of_birth"]:
        exposure_row["date_of_birth"] = mask_value("dob", exposure_row["date_of_birth"])

    values = defaultdict(set)                          # pii_type -> masked values
    for r in rows("""SELECT v.pii_type, v.value FROM breach_mentions m
                     JOIN breach_mention_values v ON v.mention_id = m.id
                     WHERE m.person_id = %s""", (person_id,)):
        values[r["pii_type"]].add(mask_value(r["pii_type"], r["value"]))

    documents = rows("""SELECT d.id, d.doc_path, d.detected_type,
                               array_agg(DISTINCT m.name) AS names_used,
                               array_agg(DISTINCT v.pii_type) FILTER (WHERE v.pii_type IS NOT NULL) AS pii_types
                        FROM breach_mentions m
                        JOIN breach_documents d ON d.id = m.document_id
                        LEFT JOIN breach_mention_values v ON v.mention_id = m.id
                        WHERE m.person_id = %s
                        GROUP BY d.id, d.doc_path, d.detected_type
                        ORDER BY d.doc_path""", (person_id,))

    # The audit trail: every merge / review / link decision about this person or a record merged into them.
    decisions = rows("""SELECT d.id, d.decision, d.decided_by, d.reason, d.person_id, d.other_person_id
                        FROM breach_er_decisions d
                        WHERE d.decision NOT IN ('skipped', 'agent')
                          AND (d.person_id = %(p)s OR d.other_person_id = %(p)s
                               OR d.person_id IN (SELECT id FROM breach_people WHERE merged_into = %(p)s)
                               OR d.other_person_id IN (SELECT id FROM breach_people WHERE merged_into = %(p)s))
                        ORDER BY d.id""", {"p": person_id})
    for d in decisions:
        d["reason"] = masked(d["reason"])

    reviews = rows("""SELECT id, item_type, suggested_by, suggestion, confidence, reason, evidence
                      FROM breach_review_items
                      WHERE status = 'open' AND (person_id = %(p)s OR other_person_id = %(p)s)""",
                   {"p": person_id})
    for r in reviews:
        r["reason"] = masked(r["reason"])
        r["evidence"] = [masked(e) for e in r["evidence"] or []]

    return {
        "person_id": person_id,
        "exposure": exposure_row,
        "values": {t: sorted(v) for t, v in sorted(values.items())},
        "documents": documents,
        "decisions": decisions,
        "open_reviews": reviews,
    }


# ═════════════════════════════ REVIEW QUEUE ════════════════════════════════════
CANDIDATE = re.compile(r"candidate person (\d+)")
FINDING = re.compile(r"finding #(\d+)")


def brief(conn, person_id):
    """Name, risk and document count of a person (following merges), for the review cards."""
    if person_id is None:
        return None
    person_id = current_person(conn, person_id)
    found = dicts(conn, """SELECT p.id AS person_id, p.full_name, e.risk_level,
                                  coalesce(e.doc_count, 0) AS doc_count, e.aliases
                           FROM breach_people p LEFT JOIN breach_exposure e ON e.person_id = p.id
                           WHERE p.id = %s""", (person_id,))
    return found[0] if found else None


@app.get("/api/reviews")
def reviews(status: str = "open"):
    """The human review queue, with everything a reviewer needs on one card."""
    with connect() as conn:
        items = dicts(conn, """SELECT id, item_type, person_id, other_person_id, suggested_by, suggestion,
                                      confidence, reason, evidence, status, decision, decision_note, decided_at
                               FROM breach_review_items WHERE status = %s ORDER BY id""", (status,))
        for item in items:
            item["person"] = brief(conn, item["person_id"])
            item["other_person"] = brief(conn, item["other_person_id"])
            item["candidates"] = [brief(conn, int(pid)) for e in item["evidence"] or []
                                  for pid in CANDIDATE.findall(e)]
            found = FINDING.search(item["reason"] or "")
            item["finding"] = get_finding(conn, int(found.group(1))) if found else None   # already masked
            item["reason"] = masked(item["reason"])
            item["evidence"] = [masked(e) for e in item["evidence"] or []]
    return items


class Decision(BaseModel):
    action: Literal["approve", "reject"]
    person_id: int | None = None          # which_person / link_finding: the person the reviewer picked
    note: str | None = None


def clear_flags(cur, person_ids):
    """A person keeps the ⚠ flag only while something about them is still open."""
    for pid in {p for p in person_ids if p}:
        cur.execute("""UPDATE breach_people SET needs_review = EXISTS (
                           SELECT 1 FROM breach_review_items r
                           WHERE r.status = 'open' AND %(p)s IN (r.person_id, r.other_person_id))
                       WHERE id = %(p)s""", {"p": pid})


@app.post("/api/reviews/{item_id}/decide")
def decide(item_id: int, body: Decision):
    """A human decision. All in one transaction: the change, the audit log, closing the item,
    clearing flags and rebuilding the exposure table — or nothing at all."""
    note = (body.note or "").strip()
    with connect() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute("""SELECT item_type, person_id, other_person_id, reason, status
                       FROM breach_review_items WHERE id = %s FOR UPDATE""", (item_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, "no such review item")
        item_type, a, b, reason, status = row
        if status != "open":
            raise HTTPException(409, "this item was already decided")
        why = f"human: {note}" if note else "human decision"

        if item_type == "merge":
            a, b = current_person(cur, a), current_person(cur, b)
            if body.action == "approve":
                if a != b:
                    merge_people(cur, a, b)
                log(cur, None, a, b, "merge_people", "human", why)
                outcome = f"merged person {b} into person {a}"
            else:
                log(cur, None, a, b, "keep_apart", "human", why)
                outcome = f"kept person {a} and person {b} apart"
            involved = [a, b]

        elif item_type == "which_person":
            fragment = current_person(cur, a)
            if body.action == "approve":
                if not body.person_id:
                    raise HTTPException(400, "pick the person this record belongs to (person_id)")
                target = current_person(cur, body.person_id)
                merge_people(cur, target, fragment)
                log(cur, None, target, fragment, "merge_people", "human", why)
                outcome = f"merged person {fragment} into person {target}"
                involved = [target]
            else:
                log(cur, None, fragment, None, "keep_apart", "human", f"{why} (a separate person)")
                outcome = f"person {fragment} stays a separate person"
                involved = [fragment]

        elif item_type == "link_finding":
            found = FINDING.search(reason or "")
            if not found:
                raise HTTPException(400, "this item does not name a finding")
            finding_id = int(found.group(1))
            if body.action == "approve":
                chosen = body.person_id or a
                if not chosen:
                    raise HTTPException(400, "pick the person this finding belongs to (person_id)")
                target = current_person(cur, chosen)
                if not link_finding(cur, finding_id, target, why):
                    raise HTTPException(409, "another person already has a mention with this name in that document")
                outcome = f"finding #{finding_id} linked to person {target}"
                involved = [target, a]
            else:
                outcome = f"finding #{finding_id} confirmed as not an individual's data"
                involved = [a]
            cur.execute("""UPDATE breach_qa_findings SET status = 'resolved'
                           WHERE extraction_id = %s AND found_by = 'agent'""", (finding_id,))
        else:
            raise HTTPException(400, f"unknown item type {item_type}")

        cur.execute("""UPDATE breach_review_items
                       SET status = 'resolved', decided_at = now(), decision = %s, decision_note = %s
                       WHERE id = %s""", (outcome, note or None, item_id))
        clear_flags(cur, involved)
        cur.execute("DELETE FROM breach_exposure")                     # rebuild: the website is current at once
        cur.execute(BUILD_EXPOSURE, {"high": HIGH, "medium": MEDIUM})

    return {"item_id": item_id, "outcome": outcome}


# ═════════════════════════════ PIPELINE RUNS & QA ══════════════════════════════
@app.get("/api/runs")
def runs(limit: int = 20):
    """The latest pipeline runs, each with its steps (status, seconds, counts after the step)."""
    with connect() as conn:
        run_list = dicts(conn, """SELECT id, started_at, finished_at, status, first_step, options, failed_step
                                  FROM breach_runs ORDER BY id DESC LIMIT %s""", (limit,))
        steps = dicts(conn, """SELECT run_id, step, status, seconds, counts, started_at, finished_at
                               FROM breach_run_steps WHERE run_id = ANY(%s) ORDER BY started_at""",
                      ([r["id"] for r in run_list],))
    by_run = defaultdict(list)
    for s in steps:
        by_run[s["run_id"]].append(s)
    for r in run_list:
        r["steps"] = by_run[r["id"]]
    return run_list


class RunRequest(BaseModel):
    no_agents: bool = False      # skip the two LLM steps
    resume: bool = False         # continue from the step where the last run failed


@app.post("/api/runs")
def start_run(body: RunRequest):
    """Start the orchestrator in the background. The website then polls GET /api/runs to show progress."""
    running = one("""SELECT id FROM breach_runs
                     WHERE status = 'running' AND started_at > now() - interval '3 hours'""")
    if running:
        raise HTTPException(409, f"run {running['id']} is still running")
    args = [sys.executable, "-m", "app.orchestrator"]
    if body.no_agents:
        args.append("--no-agents")
    if body.resume:
        args.append("--resume")
    subprocess.Popen(args, cwd=BACKEND, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    return {"started": True, "command": " ".join(args[1:])}


@app.get("/api/qa")
def qa(status: str = "open", severity: str | None = None):
    """QA findings, worst first."""
    sql = """SELECT id, check_name, severity, person_id, other_person_id, document_id, extraction_id,
                    message, suggested_action, found_by, status, created_at
             FROM breach_qa_findings WHERE status = %(status)s"""
    params = {"status": status}
    if severity:
        sql += " AND severity = %(severity)s"
        params["severity"] = severity
    sql += " ORDER BY CASE severity WHEN 'critical' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, id"
    result = rows(sql, params)
    for r in result:
        r["message"] = masked(r["message"])
    return result