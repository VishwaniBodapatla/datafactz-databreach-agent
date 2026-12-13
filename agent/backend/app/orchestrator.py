"""orchestrator.py — runs the whole pipeline with ONE command, and records every run.

    parse → detect → match → consolidate → er_agent → qa_agent → exposure → qa_checks

Each step runs exactly as you would run it by hand (python -m app....), as its own process:
the step files stay unchanged, a crash in one step cannot break the orchestrator, output streams live.
Every step is incremental, so running the pipeline again only processes what is new.

Recorded in the database (the website's run screen reads these):
    breach_runs       one row per run: start, end, status (running/done/failed/stopped), failed step
    breach_run_steps  one row per step: time, exit code, a snapshot of counts after the step
and in a log file per run: logs/run_<id>.log

The orchestrator never keeps a database connection open while a step runs (Neon closes idle
connections): each write opens a short connection and closes it.

Run from the backend folder:
    python -m app.orchestrator                  the whole pipeline
    python -m app.orchestrator --resume         continue from the step where the last run failed/stopped
    python -m app.orchestrator --from match     start at a given step
    python -m app.orchestrator --only exposure  just one step
    python -m app.orchestrator --no-agents      skip the two LLM steps (no API cost; they catch up next run)
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.types.json import Jsonb

load_dotenv()

DB_URL = (os.getenv("DATABASE_URL_DIRECT") or os.environ["DATABASE_URL"]).replace(
    "postgresql+psycopg://", "postgresql://")
BACKEND = Path(__file__).resolve().parents[1]          # the backend folder (where you run python -m ...)
LOG_DIR = BACKEND / "logs"

# (step name, module, extra arguments) — in pipeline order
STEPS = [
    ("parse",       "app.parsers.pipeline.parse_and_store",  []),
    ("detect",      "app.extractor.detect_pii",              []),
    ("match",       "app.entity_resolution.match_people",    []),
    ("consolidate", "app.entity_resolution.consolidate",     []),
    ("er_agent",    "app.agents.er_adjudicator",             []),
    ("qa_agent",    "app.agents.qa_auditor",                 ["--agent"]),
    ("exposure",    "app.exposure.build_exposure",           []),
    ("qa_checks",   "app.agents.qa_auditor",                 []),
]
STEP_NAMES = [name for name, _, _ in STEPS]
AGENT_STEPS = {"er_agent", "qa_agent"}

CREATE_TABLES = """
CREATE TABLE IF NOT EXISTS breach_runs (
    id           BIGSERIAL PRIMARY KEY,
    started_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at  TIMESTAMPTZ,
    status       TEXT NOT NULL DEFAULT 'running',     -- running / done / failed / stopped
    first_step   TEXT NOT NULL,
    options      TEXT,
    failed_step  TEXT,
    log_file     TEXT
);
CREATE TABLE IF NOT EXISTS breach_run_steps (
    run_id       BIGINT NOT NULL REFERENCES breach_runs(id) ON DELETE CASCADE,
    step         TEXT NOT NULL,
    started_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at  TIMESTAMPTZ,
    status       TEXT NOT NULL DEFAULT 'running',     -- running / done / failed / stopped / skipped
    exit_code    INTEGER,
    seconds      NUMERIC(10, 1),
    counts       JSONB,                               -- snapshot after the step
    PRIMARY KEY (run_id, step)
);
ALTER TABLE breach_documents ADD COLUMN IF NOT EXISTS detected_at TIMESTAMPTZ;
"""

# What the database looks like after each step (shown in the summary and, later, in the website).
COUNTS = {
    "documents":     "SELECT count(*) FROM breach_documents",
    "quarantined":   "SELECT count(*) FROM breach_documents WHERE status = 'quarantined'",
    "findings":      "SELECT count(*) FROM breach_extractions",
    "mentions":      "SELECT count(*) FROM breach_mentions",
    "people":        "SELECT count(*) FROM breach_people WHERE merged_into IS NULL",
    "open_reviews":  "SELECT count(*) FROM breach_review_items WHERE status = 'open'",
    "exposure_rows": "SELECT count(*) FROM breach_exposure",
    "qa_open":       "SELECT count(*) FROM breach_qa_findings WHERE status = 'open'",
}


# ── 1. Short database connections ────────────────────────────────────────────
def db(sql, params=None, fetch=False):
    """Open a connection, run one statement, close. Nothing stays open while a step runs."""
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        result = conn.execute(sql, params)
        return result.fetchone() if fetch else None


def snapshot():
    """Counts of the main tables. A table that does not exist yet (fresh database) counts as None."""
    out = {}
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        for name, sql in COUNTS.items():
            try:
                out[name] = conn.execute(sql).fetchone()[0]
            except psycopg.errors.UndefinedTable:
                out[name] = None
    return out


# ── 2. One step ──────────────────────────────────────────────────────────────
def run_step(run_id, name, module, args, log):
    """Run one step as `python -m module args`, stream its output, record the result. Returns the exit code."""
    db("INSERT INTO breach_run_steps (run_id, step) VALUES (%s, %s)", (run_id, name))
    banner = f"\n{'=' * 70}\n▶ {name}   (python -m {module} {' '.join(args)})\n{'=' * 70}\n"
    print(banner, end="")
    log.write(banner)

    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    start = time.time()
    process = subprocess.Popen([sys.executable, "-m", module, *args], cwd=BACKEND, env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, encoding="utf-8", errors="replace")
    try:
        for line in process.stdout:                     # live output, also saved to the log
            print(line, end="")
            log.write(line)
        code = process.wait()
        status = "done" if code == 0 else "failed"
    except KeyboardInterrupt:                           # Ctrl+C: stop the step, record it, then stop the run
        process.terminate()
        process.wait()
        code, status = None, "stopped"

    db("""UPDATE breach_run_steps SET finished_at = now(), status = %s, exit_code = %s, seconds = %s, counts = %s
          WHERE run_id = %s AND step = %s""",
       (status, code, round(time.time() - start, 1), Jsonb(snapshot()), run_id, name))
    if status == "stopped":
        raise KeyboardInterrupt
    return code


# ── 3. Which steps, and the summary ──────────────────────────────────────────
def choose_steps():
    """Which steps this run does, from the command-line options."""
    if "--only" in sys.argv:
        step = sys.argv[sys.argv.index("--only") + 1]
        if step not in STEP_NAMES:
            sys.exit(f"Unknown step '{step}'. Steps: {', '.join(STEP_NAMES)}")
        return [s for s in STEPS if s[0] == step]
    start = "parse"
    if "--from" in sys.argv:
        start = sys.argv[sys.argv.index("--from") + 1]
    elif "--resume" in sys.argv:
        row = db("""SELECT failed_step FROM breach_runs
                    WHERE status IN ('failed', 'stopped') AND failed_step IS NOT NULL
                    ORDER BY id DESC LIMIT 1""", fetch=True)
        if not row:
            sys.exit("Nothing to resume: the last runs all finished.")
        start = row[0]
        print(f"Resuming from step '{start}'")
    if start not in STEP_NAMES:
        sys.exit(f"Unknown step '{start}'. Steps: {', '.join(STEP_NAMES)}")
    return STEPS[STEP_NAMES.index(start):]


def print_summary(run_id):
    print(f"\n{'=' * 70}\nRun {run_id} summary\n{'=' * 70}")
    print(f"  {'step':12} {'status':8} {'seconds':>8}   people  findings  reviews  qa_open")
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        rows = conn.execute("""SELECT step, status, seconds, counts FROM breach_run_steps
                               WHERE run_id = %s ORDER BY started_at""", (run_id,)).fetchall()
    for step, status, seconds, counts in rows:
        c = counts or {}
        print(f"  {step:12} {status:8} {seconds or 0:8}   {c.get('people')!s:>6}  {c.get('findings')!s:>8}  "
              f"{c.get('open_reviews')!s:>7}  {c.get('qa_open')!s:>7}")


def finish_run(run_id, status, failed_step=None):
    db("UPDATE breach_runs SET finished_at = now(), status = %s, failed_step = %s WHERE id = %s",
       (status, failed_step, run_id))


# ── 4. Main ──────────────────────────────────────────────────────────────────
def main():
    no_agents = "--no-agents" in sys.argv
    LOG_DIR.mkdir(exist_ok=True)

    with psycopg.connect(DB_URL, autocommit=True) as conn:
        conn.execute(CREATE_TABLES)
    steps = choose_steps()

    run_id = db("INSERT INTO breach_runs (first_step, options) VALUES (%s, %s) RETURNING id",
                (steps[0][0], " ".join(sys.argv[1:])), fetch=True)[0]
    log_path = LOG_DIR / f"run_{run_id}.log"
    db("UPDATE breach_runs SET log_file = %s WHERE id = %s", (str(log_path), run_id))
    print(f"Run {run_id}: {' → '.join(s[0] for s in steps)}   (log: {log_path})")

    current = None
    try:
        with open(log_path, "w", encoding="utf-8") as log:
            for name, module, args in steps:
                current = name
                if no_agents and name in AGENT_STEPS:
                    db("""INSERT INTO breach_run_steps (run_id, step, finished_at, status)
                          VALUES (%s, %s, now(), 'skipped')""", (run_id, name))
                    print(f"\n▶ {name}: skipped (--no-agents)")
                    continue
                code = run_step(run_id, name, module, args, log)
                if code != 0:
                    finish_run(run_id, "failed", name)
                    print_summary(run_id)
                    print(f"\nRun {run_id} FAILED at step '{name}' (exit code {code}). "
                          f"Fix it, then continue with:  python -m app.orchestrator --resume")
                    sys.exit(1)
    except KeyboardInterrupt:
        finish_run(run_id, "stopped", current)
        print_summary(run_id)
        print(f"\nRun {run_id} stopped at step '{current}'. Continue with:  python -m app.orchestrator --resume")
        sys.exit(130)

    finish_run(run_id, "done")
    print_summary(run_id)
    print(f"\nRun {run_id} done.")


if __name__ == "__main__":
    main()