"""manifest.py — write the answer key.

out/manifest/
  header.json                     seed, version, config hash, counts
  persons.jsonl                   every person card (individuals + staff)
  documents.jsonl                 every file: path, type, template, problem, sha256, attachments
  plants.jsonl                    every planted PII value (the core of the answer key)
  traps.jsonl                     every look-alike that must NOT be flagged
  edge_cases.jsonl                every tricky case + the correct outcome
  expected_exposure.csv           GOLD exposure table (recoverable PII only)
  expected_exposure_all.csv       same, also counting PII inside locked/corrupt files
"""

import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from corpusgen import __version__
from corpusgen.models import EXPOSURE_FLAG, FLAG_COLUMNS, Person, Role


def _jsonl(path: Path, items) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for item in items:
            f.write(item.model_dump_json() + "\n")


def exposure_rows(plan, recoverable_only: bool) -> list[dict]:
    """One row per person who appears in at least one document."""
    people: dict[str, Person] = {p.person_id: p for p in plan.people + plan.staff}
    flags = defaultdict(set)
    docs = defaultdict(set)
    for d in plan.docs:
        for p in d.plants:
            if recoverable_only and not p.recoverable:
                continue
            docs[p.person_id].add(d.doc_id)
            flag = EXPOSURE_FLAG[p.element]
            if flag:
                flags[p.person_id].add(flag)

    rows = []
    for pid in sorted(docs):
        person = people[pid]
        row = {
            "person_id": pid,
            "role": person.role.value,
            "full_name": person.full_name,
            "aliases": " | ".join(a.text for a in person.aliases),
            "date_of_birth": person.dob.isoformat() if person.dob else "",
        }
        # Flag columns are prefixed so they never collide with identity columns
        # (e.g. the person's date_of_birth vs. the exposed_dob yes/no flag).
        for col in FLAG_COLUMNS:
            row[f"exposed_{col}"] = pid in flags and col in flags[pid]
        row["doc_count"] = len(docs[pid])
        row["doc_ids"] = " ".join(sorted(docs[pid]))
        rows.append(row)
    return rows


def write_manifest(out_dir: Path, plan, config, config_path: Path) -> dict:
    m = out_dir / "manifest"
    m.mkdir(parents=True, exist_ok=True)

    top = [d for d in plan.docs if not d.parent_ids]
    header = {
        "generator": "corpusgen",
        "generator_version": __version__,
        "seed": config.seed,
        "config_file": config_path.name,
        "config_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
        "counts": {
            "top_level_files": len(top),
            "attachments": len(plan.docs) - len(top),
            "individuals": sum(p.role == Role.INDIVIDUAL for p in plan.people),
            "staff": len(plan.staff),
            "plants": sum(len(d.plants) for d in plan.docs),
            "traps": sum(len(d.traps) for d in plan.docs),
            "edge_cases": len(plan.edge_cases),
            "file_types": dict(sorted(Counter(d.file_type for d in top).items())),
            "problems": dict(sorted(Counter(d.problem.value for d in plan.docs).items())),
        },
        "policy": config.policy.model_dump(),
    }
    (m / "header.json").write_text(json.dumps(header, indent=2), encoding="utf-8")

    _jsonl(m / "persons.jsonl", plan.people + plan.staff)
    _jsonl(m / "documents.jsonl",
           [d.model_copy(update={"blocks": [], "plants": [], "traps": []}) for d in plan.docs])
    _jsonl(m / "plants.jsonl", [p for d in plan.docs for p in d.plants])
    _jsonl(m / "traps.jsonl", [t for d in plan.docs for t in d.traps])
    _jsonl(m / "edge_cases.jsonl", plan.edge_cases)

    for name, recoverable_only in [("expected_exposure.csv", True), ("expected_exposure_all.csv", False)]:
        rows = exposure_rows(plan, recoverable_only)
        with open(m / name, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    return header
