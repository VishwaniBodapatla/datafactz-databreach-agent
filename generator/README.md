# corpusgen

Synthetic breach-dump generator for DataFactZ Use Case 3. It produces a messy
multi-format corpus **and** a ground-truth manifest (the answer key) in one
reproducible run. All identities are synthetic: no real personal data is used anywhere.

## Quick start

    pip install -r requirements.txt
    python -m corpusgen generate --config corpus.dev.yaml --out out_dev     # 100 files, ~5 s
    python -m corpusgen verify   --config corpus.dev.yaml --out out_dev
    python -m corpusgen check-determinism --config corpus.dev.yaml
    python -m pytest -q tests

Full size (520 files, 160 people): use `--config corpus.yaml --out out_full`.

## Output

    out_dev/
      corpus/      the "breach dump": PDF, scanned PDF, DOCX, XLSX, CSV, EML (+attachments), HTML, TXT, PNG
      manifest/    the answer key
        header.json                 seed, versions, config hash, counts
        persons.jsonl               every synthetic person (individuals + staff)
        documents.jsonl             every file: path, type, template, problem, password, sha256, attachments
        plants.jsonl                every planted PII value: doc, person, element, surface, normalized, locator
        traps.jsonl                 look-alikes that must NOT be flagged
        edge_cases.jsonl            every planted tricky case + the correct outcome
        expected_exposure.csv       gold exposure table (recoverable PII)
        expected_exposure_all.csv   same, including PII inside locked / corrupt files

## How it works (4 stages)

| Stage | Code | Output |
|---|---|---|
| 1 World | `world/` | 160 synthetic people + staff (`build.py`, `generators.py`, `names.py`) |
| 2 Scenarios | `scenarios.py` | name variants, shared names, partial-SSN chains, roster |
| 3 Planner | `plan/` | one DocSpec per file; templates write text AND the answer key in the same call |
| 4 Render | `render/` | real files; deterministic (fixed timestamps, bundled font, seeded noise) |

Every random choice uses a private, named dice set derived from the master seed
(`seeding.py`), so the same seed reproduces the same corpus byte for byte on any machine.

## Design decisions to defend

- **Safe by construction:** phones 555-01xx, emails on example.com/.org/.net, cards on a test prefix,
  fictional company on a `.example` domain. SSNs are valid-shaped random numbers (confirm with mentor).
- **Employee signatures are traps**, not exposures (`policy.employee_signature_is_exposure`).
- **Last-4 SSN / card references** identify people but do not set an exposure flag.
- **PII inside locked / corrupt files** is recorded with `recoverable=false`; gold table produced both ways.
- **One format per column** inside a document; formats vary across documents.
