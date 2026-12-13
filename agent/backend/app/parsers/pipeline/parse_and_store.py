"""parse_and_store.py — pipeline step 1: read every file from S3, parse it, save it in Neon.

Tables (prefixed so they never clash with other projects in the same database):
    breach_documents   one row per file (and per email attachment)
    breach_segments    one row per piece of text, linked to its document

Run from the backend folder:
    python -m app.parsers.pipeline.parse_and_store              all files
    python -m app.parsers.pipeline.parse_and_store --limit 5    only the first 5 (for testing)
    python -m app.parsers.pipeline.parse_and_store --reset      empty the tables first, then parse all

Re-running is safe:
    same file, same sha256  -> skipped
    file changed            -> old rows deleted, file parsed again
    new file                -> parsed and inserted

Network problems do not stop the run:
    a download that times out is retried (S3 client retries + 3 attempts); if it still fails,
    the file is reported and skipped, and the step exits with an error so the next run retries it
    a database connection closed by the server (Neon closes idle connections) is reopened once
"""

import hashlib
import io
import os
import sys
import time
import zipfile
from collections import Counter
from pathlib import PurePosixPath

import boto3
import psycopg
from botocore.config import Config
from dotenv import load_dotenv

load_dotenv()   # must run BEFORE importing the parsers: OCR reads its settings from .env

from app.parsers.base import ParsedDocument, ParseStatus   # noqa: E402
from app.parsers.docx import parse_docx                    # noqa: E402
from app.parsers.email import parse_eml                    # noqa: E402
from app.parsers.ocr import ocr_pdf_pages, parse_image     # noqa: E402
from app.parsers.pdf import parse_pdf                      # noqa: E402
from app.parsers.sheet import parse_csv, parse_xlsx        # noqa: E402
from app.parsers.text import parse_html, parse_txt         # noqa: E402

MAX_BYTES = 50 * 1024 * 1024     # bigger files are not parsed
MAX_DEPTH = 3                    # email inside email inside email... stop here

BUCKET = os.environ["S3_BUCKET_NAME_CORPUS"]
PREFIX = os.getenv("S3_PREFIX", "")
DB_URL = (os.getenv("DATABASE_URL_DIRECT") or os.environ["DATABASE_URL"]).replace(
    "postgresql+psycopg://", "postgresql://")

# S3 client: retry failed calls (with back-off), and don't wait forever on a slow connection.
S3_CONFIG = Config(retries={"max_attempts": 5, "mode": "standard"}, connect_timeout=10, read_timeout=60)


# ── 1. Tables ────────────────────────────────────────────────────────────────
CREATE_TABLES = """
CREATE TABLE IF NOT EXISTS breach_documents (
    id             BIGSERIAL PRIMARY KEY,
    doc_path       TEXT NOT NULL UNIQUE,      -- HR/Letters/hr_letter_0002.pdf  (attachments: mail.eml > file.pdf)
    file_location  TEXT NOT NULL,             -- HR/Letters                     (attachments: the email's path)
    file_name      TEXT NOT NULL,             -- hr_letter_0002.pdf
    parent_id      BIGINT REFERENCES breach_documents(id) ON DELETE CASCADE,  -- the email an attachment came from
    sha256         TEXT NOT NULL,
    size_bytes     BIGINT,
    detected_type  TEXT NOT NULL,
    status         TEXT NOT NULL,             -- ok / needs_ocr / quarantined
    note           TEXT,
    ocr_pages      INTEGER[] NOT NULL DEFAULT '{}',
    parsed_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS breach_segments (
    id           BIGSERIAL PRIMARY KEY,
    document_id  BIGINT NOT NULL REFERENCES breach_documents(id) ON DELETE CASCADE,
    seq          INTEGER NOT NULL,            -- 1, 2, 3... order inside the document
    text         TEXT NOT NULL,
    location     TEXT NOT NULL,               -- page 1 table 1 row 3
    kind         TEXT NOT NULL,               -- paragraph / table_row / email_header / ocr_text
    headers      TEXT[]
);

CREATE INDEX IF NOT EXISTS breach_segments_document_id_idx ON breach_segments(document_id);
CREATE INDEX IF NOT EXISTS breach_documents_sha256_idx ON breach_documents(sha256);
"""


# ── 2. Router: what kind of file is this, and which parser reads it? ─────────
def extension_of(doc_path: str) -> str:
    """'a/b.PDF' -> 'pdf';  'mail.eml > report.xlsx' -> 'xlsx'."""
    return PurePosixPath(doc_path.split(" > ")[-1]).suffix.lower().lstrip(".")


def detect_type(data: bytes, doc_path: str) -> str:
    """Look at the first bytes of the file. Never trust the extension."""
    if not data:
        return "empty"
    head = data[:1024]
    if b"%PDF" in head:
        return "pdf"
    if data.startswith(b"\x89PNG"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"PK\x03\x04"):                       # zip: docx and xlsx are zips inside
        try:
            names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        except Exception:
            return "zip"
        if any(n.startswith("word/") for n in names):
            return "docx"
        if any(n.startswith("xl/") for n in names):
            return "xlsx"
        return "zip"
    if data.startswith(b"\xd0\xcf\x11\xe0"):                 # old Office or encrypted Office
        return "ole"
    if b"\x00" in head:
        return "unknown"
    text = head.decode("utf-8", errors="replace").lower()
    if text.lstrip().startswith(("<!doctype html", "<html")):
        return "html"
    first_lines = text.splitlines()[:30]
    if any(l.startswith("from:") for l in first_lines) and any(l.startswith("subject:") for l in first_lines):
        return "eml"
    if extension_of(doc_path) in ("csv", "tsv"):
        return "csv"
    return "txt"


def parse_bytes(data: bytes, doc_path: str, depth: int = 0, sha256: str | None = None) -> ParsedDocument:
    """Send the file to the right parser. Emails call this again for each attachment."""
    sha256 = sha256 or hashlib.sha256(data).hexdigest()
    kind = detect_type(data, doc_path)

    def quarantine(note):
        return ParsedDocument(doc_path=doc_path, detected_type=kind, sha256=sha256,
                              status=ParseStatus.QUARANTINED, note=note)

    if kind == "empty":
        return quarantine("empty file")
    if len(data) > MAX_BYTES:
        return quarantine(f"file too large ({len(data):,} bytes)")

    if kind == "pdf":
        doc = parse_pdf(data, doc_path, sha256)
        if doc.ocr_pages:                                     # scanned pages -> OCR
            doc = ocr_pdf_pages(data, doc)
    elif kind in ("png", "jpg"):
        doc = parse_image(data, doc_path, sha256, detected_type=kind)
    elif kind == "eml":
        child = (lambda raw, path: parse_bytes(raw, path, depth + 1)) if depth < MAX_DEPTH else None
        doc = parse_eml(data, doc_path, sha256, parse_attachment=child)
    elif kind == "docx":
        doc = parse_docx(data, doc_path, sha256)
    elif kind == "xlsx":
        doc = parse_xlsx(data, doc_path, sha256)
    elif kind == "csv":
        doc = parse_csv(data, doc_path, sha256)
    elif kind == "html":
        doc = parse_html(data, doc_path, sha256)
    elif kind == "txt":
        doc = parse_txt(data, doc_path, sha256)
    else:
        return quarantine(f"unsupported or unrecognized file content ({kind})")

    # Flag files whose extension lies about their content (e.g. a Word file named .pdf).
    ext = extension_of(doc_path)
    if ext and ext != kind and not (ext == "jpeg" and kind == "jpg"):
        warning = f"extension .{ext} but content is {kind}"
        doc = doc.model_copy(update={"note": f"{doc.note}; {warning}" if doc.note else warning})
    return doc


def parse_safely(data: bytes, doc_path: str, sha256: str) -> ParsedDocument:
    """A crashing parser must not stop the whole run: save the file as quarantined instead."""
    try:
        return parse_bytes(data, doc_path, sha256=sha256)
    except Exception as e:
        return ParsedDocument(doc_path=doc_path, detected_type="unknown", sha256=sha256,
                              status=ParseStatus.QUARANTINED,
                              note=f"parser crashed: {type(e).__name__}: {e}")


# ── 3. Small helpers ─────────────────────────────────────────────────────────
def split_path(doc_path: str) -> tuple[str, str]:
    """'HR/Letters/a.pdf' -> ('HR/Letters', 'a.pdf');  'Mail/x.eml > b.xlsx' -> ('Mail/x.eml', 'b.xlsx')."""
    if " > " in doc_path:
        location, name = doc_path.rsplit(" > ", 1)
        return location, name
    path = PurePosixPath(doc_path)
    return str(path.parent), path.name


def clean(text):
    """Postgres refuses the NUL character inside text; remove it."""
    return None if text is None else text.replace("\x00", "")


def list_keys(s3):
    """Every file key in the bucket under PREFIX."""
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=PREFIX):
        for obj in page.get("Contents", []):
            if not obj["Key"].endswith("/"):
                yield obj["Key"]


def download(s3, key, attempts=3):
    """Download one file from S3. A network hiccup while reading is retried (after 2s, 4s) before giving up."""
    for attempt in range(1, attempts + 1):
        try:
            return s3.get_object(Bucket=BUCKET, Key=key)["Body"].read()
        except Exception:
            if attempt == attempts:
                raise
            time.sleep(2 * attempt)


def connect():
    return psycopg.connect(DB_URL, autocommit=True)


# ── 4. Save one parsed document (and its attachments) ────────────────────────
def save_document(cur, doc: ParsedDocument, size_bytes=None, parent_id=None) -> int:
    location, name = split_path(doc.doc_path)
    cur.execute(
        """INSERT INTO breach_documents (doc_path, file_location, file_name, parent_id, sha256,
                                         size_bytes, detected_type, status, note, ocr_pages)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           RETURNING id""",
        (doc.doc_path, location, name, parent_id, doc.sha256, size_bytes,
         doc.detected_type, doc.status.value, clean(doc.note), doc.ocr_pages),
    )
    doc_id = cur.fetchone()[0]

    # Only the document's own segments. Attachment text is saved under the attachment's own row.
    own = [s for s in doc.segments if s.attachment is None or s.attachment == name]
    cur.executemany(
        """INSERT INTO breach_segments (document_id, seq, text, location, kind, headers)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        [(doc_id, i, clean(s.text), s.location, s.kind.value, s.headers) for i, s in enumerate(own, 1)],
    )

    for child in doc.attachments:
        save_document(cur, child, parent_id=doc_id)
    return doc_id


def store(conn, doc, doc_path, size_bytes):
    """Replace this file's rows, all or nothing. If the server closed the connection while we were
    downloading or parsing, reconnect once and try again (safe: the transaction is all or nothing).
    Returns the connection to keep using."""
    for attempt in (1, 2):
        try:
            with conn.transaction():
                conn.execute("DELETE FROM breach_documents WHERE doc_path = %s", (doc_path,))
                with conn.cursor() as cur:
                    save_document(cur, doc, size_bytes=size_bytes)
            return conn
        except psycopg.OperationalError:
            if attempt == 2:
                raise
            print("      database connection was closed: reconnecting")
            conn = connect()


# ── 5. Main loop ─────────────────────────────────────────────────────────────
def main():
    reset = "--reset" in sys.argv
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None

    s3 = boto3.client("s3", config=S3_CONFIG)
    counts = Counter()

    conn = connect()
    try:
        conn.execute(CREATE_TABLES)
        if reset:
            conn.execute("TRUNCATE breach_documents CASCADE")
            print("Tables emptied.")

        # Ask the DB once: which files do we already have, and what was their sha256?
        known = {path: sha for path, sha in conn.execute(
            "SELECT doc_path, sha256 FROM breach_documents WHERE parent_id IS NULL")}

        keys = list(list_keys(s3))[:limit]
        for n, key in enumerate(keys, start=1):
            doc_path = key[len(PREFIX):]
            try:
                data = download(s3, key)
            except Exception as error:                 # still failing: skip it, the next run retries it
                print(f"[{n}/{len(keys)}] FAILED   download {doc_path}: {type(error).__name__}: {error}")
                counts["download_failed"] += 1
                continue
            sha256 = hashlib.sha256(data).hexdigest()

            if known.get(doc_path) == sha256:
                action = "skipped"
            else:
                doc = parse_safely(data, doc_path, sha256)
                conn = store(conn, doc, doc_path, len(data))
                action = "updated" if doc_path in known else "inserted"
                print(f"[{n}/{len(keys)}] {action:8} {doc.detected_type:5} {doc.status.value:12} {doc_path}")
            counts[action] += 1
    finally:
        conn.close()

    # ── 6. Summary (fresh connection: the old one may have sat idle during downloads) ──
    print(f"\nThis run: {dict(counts)}")
    with connect() as conn:
        print("\nIn the database (type / status / count):")
        for row in conn.execute("""SELECT detected_type, status, count(*) FROM breach_documents
                                   GROUP BY 1, 2 ORDER BY 1, 2"""):
            print(f"  {row[0]:8} {row[1]:12} {row[2]}")
        total = conn.execute("SELECT count(*) FROM breach_segments").fetchone()[0]
        print(f"  segments: {total}")

    if counts["download_failed"]:
        sys.exit(f"{counts['download_failed']} file(s) could not be downloaded: run again to retry them")


if __name__ == "__main__":
    main()