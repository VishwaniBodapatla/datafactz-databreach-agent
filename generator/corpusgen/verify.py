"""verify.py — prove the corpus and the answer key agree.

Checks:
  1. every top-level file exists and its sha256 matches the manifest
  2. quotas from the config are met (file types, edge cases, traps, problems)
  3. every planted value is REALLY in its file (text-readable files only;
     images, locked and corrupt files are reported as skipped, not passed)
"""

import hashlib
import html
import io
import json
import re
from collections import Counter
from email import policy
from email.parser import BytesParser
from pathlib import Path

from corpusgen.models import DocSpec, Plant, Trap
from corpusgen.plan.planner import exact_counts

UNREADABLE = {"password_protected", "corrupt", "zero_byte", "spreadsheet_image"}


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def extract_text(data: bytes, fmt: str) -> str:
    """Plain text from a file, by its REAL format."""
    if fmt in ("txt", "csv"):
        return data.decode("utf-8")
    if fmt == "html":
        return html.unescape(re.sub(r"<[^>]+>", " ", data.decode("utf-8")))
    if fmt == "pdf":
        from pypdf import PdfReader
        return " ".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
    if fmt == "docx":
        from docx import Document
        d = Document(io.BytesIO(data))
        parts = [p.text for p in d.paragraphs]
        parts += [c.text for t in d.tables for r in t.rows for c in r.cells]
        return "\n".join(parts)
    if fmt == "xlsx":
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data))
        return "\n".join(str(v) for ws in wb for row in ws.iter_rows(values_only=True) for v in row if v)
    if fmt == "eml":
        msg = BytesParser(policy=policy.default).parsebytes(data)
        parts = [f"{k}: {v}" for k, v in msg.items()]
        body = msg.get_body(preferencelist=("plain",))
        text = body.get_content() if body else ""
        # Quoted replies start each line with "> " (or ">> "); remove the markers.
        parts.append(re.sub(r"(?m)^(>\s?)+", "", text))
        return "\n".join(parts)
    raise ValueError(fmt)


def _load(path: Path, model):
    return [model.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines()]


def verify(out_dir: Path, config) -> tuple[bool, list[str]]:
    m, corpus = out_dir / "manifest", out_dir / "corpus"
    docs = _load(m / "documents.jsonl", DocSpec)
    plants = _load(m / "plants.jsonl", Plant)
    traps = _load(m / "traps.jsonl", Trap)
    cases = [json.loads(line) for line in (m / "edge_cases.jsonl").read_text(encoding="utf-8").splitlines()]
    errors, notes = [], []
    top = [d for d in docs if not d.parent_ids]

    # 1. files + hashes
    for d in top:
        f = corpus / d.path
        if not f.exists():
            errors.append(f"missing file {d.path}")
        elif hashlib.sha256(f.read_bytes()).hexdigest() != d.sha256:
            errors.append(f"hash mismatch {d.path}")

    # 2. quotas
    want_types = exact_counts(config.documents.total, config.documents.file_type_mix)
    got_types = Counter(d.file_type for d in top)
    if dict(got_types) != {k: v for k, v in want_types.items() if v}:
        errors.append(f"file types {dict(got_types)} != {want_types}")
    ec, kinds = config.edge_cases, Counter(c["kind"] for c in cases)
    for kind, want in [("name_variant", ec.name_variants),
                       ("partial_id_chain", ec.partial_id_chains),
                       ("shared_name", ec.shared_name_pairs - ec.ambiguous_shared_pairs),
                       ("ambiguous_shared_name", ec.ambiguous_shared_pairs)]:
        if kinds[kind] != want:
            errors.append(f"edge case {kind}: {kinds[kind]} != {want}")
    if any(not c["doc_ids"] for c in cases):
        errors.append("an edge case has no documents")
    tq, tk = config.traps, Counter(t.kind.value for t in traps)
    for kind, want in [("ssn_like_order_number", tq.ssn_like_order_numbers), ("invalid_ssn", tq.invalid_ssns),
                       ("luhn_failing_number", tq.luhn_failing_numbers), ("test_record", tq.test_records),
                       ("template_placeholder", tq.template_placeholders)]:
        if tk[kind] < want:
            errors.append(f"trap {kind}: {tk[kind]} < {want}")
    pk = Counter(d.problem.value for d in docs)
    for kind, want in config.problem_files.model_dump().items():
        if pk[kind] != want:
            errors.append(f"problem {kind}: {pk[kind]} != {want}")

    # 3. every planted value really is in its file
    by_doc_p, by_doc_t = {}, {}
    for p in plants:
        by_doc_p.setdefault(p.doc_id, []).append(p)
    for t in traps:
        by_doc_t.setdefault(t.doc_id, []).append(t)
    by_id = {d.doc_id: d for d in docs}
    checked = skipped = 0
    for d in docs:
        items = by_doc_p.get(d.doc_id, []) + by_doc_t.get(d.doc_id, [])
        if not items:
            continue
        fmt = d.real_format or d.file_type
        if fmt in ("scanned_pdf", "png") or d.problem.value in UNREADABLE:
            skipped += len(items)
            continue
        if d.parent_ids:                       # attachment: read it out of its first email
            data = _attachment_bytes(corpus / by_id[d.parent_ids[0]].path, d)
        else:
            data = (corpus / d.path).read_bytes()
        text = squash(extract_text(data, fmt))
        for item in items:
            checked += 1
            if squash(item.surface) not in text:
                errors.append(f"{d.doc_id} ({fmt}): '{item.surface}' not found")
    notes.append(f"{checked} planted values found in their files; "
                 f"{skipped} skipped (images / locked / corrupt — need OCR or a password)")
    return not errors, errors + notes


def _attachment_bytes(eml_path: Path, att: DocSpec) -> bytes:
    msg = BytesParser(policy=policy.default).parsebytes(eml_path.read_bytes())
    for part in msg.iter_attachments():
        if part.get_filename().endswith(f"{att.doc_id[-4:]}.{att.path.rsplit('.', 1)[-1]}"):
            return part.get_content()
    raise FileNotFoundError(f"attachment {att.doc_id} not in {eml_path.name}")
