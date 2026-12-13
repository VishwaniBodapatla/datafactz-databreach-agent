"""score_exposure.py — grade the pipeline against the generator's answer key.

This is the ONLY program that reads the answer key (generator/out_full/manifest). The pipeline never does.

What it measures:
  1. People          each of our rows is matched to a real person by "who owns these values"
                     (every SSN/email/phone... we linked is looked up in plants.jsonl).
                     person recall    = real individuals we found / real individuals
                     person precision = our rows that are exactly one real individual / our rows
                     plus: resolved exactly right, split, mixed, staff, rows matching nobody, missed
  2. Flags           per PII type: precision, recall, F1, accuracy on (person, type) cells
  3. Documents       precision / recall on (person, document) pairs (documents matched by SHA-256)
  4. Edge cases      pass / fail per planted trap, summarized by kind
  5. LLM usage       tokens per config and model (from breach_llm_calls, if it exists)
A JSON copy of the results is saved in reports/score_<date>_<time>.json.

Run from the backend folder:
    python scripts/score_exposure.py
    python scripts/score_exposure.py --manifest ../../generator/out_dev/manifest
    python scripts/score_exposure.py --label "openai cheap+strong"      (saved in the report)
"""

import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import psycopg
from dotenv import load_dotenv

load_dotenv()

DB_URL = (os.getenv("DATABASE_URL_DIRECT") or os.environ["DATABASE_URL"]).replace(
    "postgresql+psycopg://", "postgresql://")
BACKEND = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = BACKEND.parents[1] / "generator" / "out_full" / "manifest"
MANIFEST = Path(sys.argv[sys.argv.index("--manifest") + 1]) if "--manifest" in sys.argv else DEFAULT_MANIFEST
LABEL = sys.argv[sys.argv.index("--label") + 1] if "--label" in sys.argv else ""

PII_TYPES = ["address", "credentials", "dob", "drivers_license", "email", "financial_account",
             "health_insurance", "medical", "passport", "payment_card", "phone", "ssn"]
KEY_ELEMENT = {"health_insurance_id": "health_insurance"}       # key name -> our name
PURE = 0.9                                                       # below this, a row mixes two people
SHOW = 12                                                        # longest list printed in full


def norm(pii_type, value):
    """Make our values and the key's values comparable."""
    value = str(value or "").strip()
    if pii_type == "email":
        return value.lower()
    if pii_type in ("ssn", "phone", "payment_card", "financial_account"):
        return re.sub(r"\D", "", value)
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def read_jsonl(name):
    with open(MANIFEST / name, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def pct(a, b):
    return f"{100 * a / b:5.1f}%" if b else "    -"


def ratio(a, b):
    return round(a / b, 4) if b else None


def show_list(items, indent="      "):
    for item in items[:SHOW]:
        print(indent + item)
    if len(items) > SHOW:
        print(f"{indent}… and {len(items) - SHOW} more")


# ── 1. Load the answer key ───────────────────────────────────────────────────
def load_key():
    persons = {p["person_id"]: p for p in read_jsonl("persons.jsonl")}
    expected = {}                                   # individuals only (staff are not affected people)
    with open(MANIFEST / "expected_exposure.csv", newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            expected[row["person_id"]] = {
                "name": row["full_name"],
                "types": {t for t in PII_TYPES if row[f"exposed_{t}"] == "True"},
                "docs": set(row["doc_ids"].split())}
    owners = defaultdict(set)                       # (type, value) -> real person(s) who own it
    for plant in read_jsonl("plants.jsonl"):
        pii_type = KEY_ELEMENT.get(plant["element"], plant["element"])
        value = norm(pii_type, plant["normalized"]) if pii_type in PII_TYPES else ""
        if value:
            owners[(pii_type, value)].add(plant["person_id"])
    aliases = defaultdict(set)                      # "tariq lee" -> {P0023}   (fallback for value-less rows)
    for pid, p in persons.items():
        for a in p["aliases"]:
            aliases[a["text"].lower()].add(pid)
    documents = read_jsonl("documents.jsonl")
    sha_to_doc = {d["sha256"]: d["doc_id"] for d in documents if d.get("sha256")}
    path_to_doc = {d["path"]: d["doc_id"] for d in documents}
    return persons, expected, owners, aliases, sha_to_doc, path_to_doc, read_jsonl("edge_cases.jsonl")


# ── 2. Load our results ──────────────────────────────────────────────────────
def load_ours(conn, sha_to_doc, path_to_doc):
    doc_map = {did: sha_to_doc.get(sha) or path_to_doc.get(path)
               for did, path, sha in conn.execute("SELECT id, doc_path, sha256 FROM breach_documents")}
    people = {}
    for pid, name, aliases, types, doc_ids, review in conn.execute(
            "SELECT person_id, full_name, aliases, exposed_types, document_ids, needs_review FROM breach_exposure"):
        people[pid] = {"name": name, "aliases": aliases, "types": set(types), "review": review,
                       "docs": {doc_map.get(d) for d in doc_ids} - {None}, "values": []}
    for pid, pii_type, value in conn.execute(
            """SELECT m.person_id, v.pii_type, v.value FROM breach_mention_values v
               JOIN breach_mentions m ON m.id = v.mention_id WHERE m.person_id = ANY(%s)""", (list(people),)):
        people[pid]["values"].append((pii_type, value))
    return people


def llm_usage(conn):
    """Tokens per config and model, if the router's log table exists."""
    try:
        return conn.execute(
            """SELECT coalesce(config, '-'), model, count(*), coalesce(sum(input_tokens), 0),
                      coalesce(sum(output_tokens), 0), count(*) FILTER (WHERE status = 'error')
               FROM breach_llm_calls GROUP BY 1, 2 ORDER BY 1, 2""").fetchall()
    except psycopg.errors.UndefinedTable:
        return []


# ── 3. Match each of our rows to a real person ───────────────────────────────
def match(person, owners, aliases):
    """Returns (real person id or None, purity, votes)."""
    votes = Counter()
    for pii_type, value in person["values"]:
        for owner in (found := owners.get((pii_type, norm(pii_type, value)), ())):
            votes[owner] += 1 / len(found)
    if votes:
        best, n = votes.most_common(1)[0]
        return best, n / sum(votes.values()), votes
    by_name = set().union(*(aliases.get(a.lower(), set()) for a in person["aliases"]))
    return (next(iter(by_name)), None, votes) if len(by_name) == 1 else (None, None, votes)


def main():
    persons, expected, owners, aliases, sha_to_doc, path_to_doc, cases = load_key()
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        people = load_ours(conn, sha_to_doc, path_to_doc)
        usage = llm_usage(conn)

    real_of, purity, key_to_ours = {}, {}, defaultdict(list)
    for pid, person in people.items():
        real, pure, votes = match(person, owners, aliases)
        real_of[pid], purity[pid] = real, (pure, votes)
        if real:
            key_to_ours[real].append(pid)

    def show(pid):
        p = people[pid]
        return f"#{pid} {p['name']} ({len(p['docs'])} docs{', REVIEW' if p['review'] else ''})"

    def is_pure(pid):
        return (purity[pid][0] or 1) >= PURE

    report = {"label": LABEL, "manifest": str(MANIFEST), "scored_at": datetime.now().isoformat(timespec="seconds")}

    # ── People ──
    found = [k for k in expected if key_to_ours[k]]
    exact = [k for k in expected if len(key_to_ours[k]) == 1 and is_pure(key_to_ours[k][0])]
    split = {k: v for k, v in key_to_ours.items() if k in expected and len(v) > 1}
    missed = [k for k in expected if not key_to_ours[k]]
    mixed = [pid for pid, (pure, _) in purity.items() if pure is not None and pure < PURE]
    staff = [pid for pid, k in real_of.items() if k and persons[k]["role"] != "individual"]
    unmatched = [pid for pid, k in real_of.items() if k is None]
    # a row is "right" when it is the ONLY row of a real individual and holds only that person's values
    right_rows = [key_to_ours[k][0] for k in exact]

    print(f"PEOPLE   real individuals: {len(expected)}   our rows: {len(people)}   manifest: {MANIFEST}\n")
    print(f"  person recall      {pct(len(found), len(expected))}   ({len(found)} of {len(expected)} individuals found)")
    print(f"  person precision   {pct(len(right_rows), len(people))}   ({len(right_rows)} of {len(people)} rows are "
          f"exactly one real individual)")
    print(f"  resolved exactly   {pct(len(exact), len(expected))}   ({len(exact)} individuals: one row, pure)\n")
    print(f"  split into several rows      {len(split):4}")
    show_list([f"{k} {expected[k]['name']:24} -> " + " | ".join(show(r) for r in rows) for k, rows in split.items()])
    print(f"  mixed (two people in a row)  {len(mixed):4}")
    show_list([f"{show(pid)} -> values of: " + ", ".join(
        f"{k} {persons[k]['first']} {persons[k]['last']} ({v:.0f})" for k, v in purity[pid][1].most_common(3))
        for pid in mixed])
    print(f"  staff counted as affected    {len(staff):4}")
    show_list([show(p) for p in staff])
    print(f"  rows matching nobody         {len(unmatched):4}")
    show_list([show(p) for p in unmatched])
    print(f"  real people missed           {len(missed):4}")
    show_list([f"{k} {expected[k]['name']}" for k in missed])

    report["people"] = {
        "real_individuals": len(expected), "our_rows": len(people),
        "person_recall": ratio(len(found), len(expected)), "person_precision": ratio(len(right_rows), len(people)),
        "resolved_exactly": ratio(len(exact), len(expected)),
        "split": len(split), "mixed": len(mixed), "staff": len(staff), "unmatched": len(unmatched), "missed": len(missed)}

    # ── Flags per PII type ──
    tp, fp, fn = Counter(), Counter(), Counter()
    doc_tp = doc_fp = doc_fn = 0
    for k, exp in expected.items():
        rows = key_to_ours[k]
        types = set().union(*(people[r]["types"] for r in rows))
        docs = set().union(*(people[r]["docs"] for r in rows))
        for t in PII_TYPES:
            tp[t] += t in types and t in exp["types"]
            fp[t] += t in types and t not in exp["types"]
            fn[t] += t not in types and t in exp["types"]
        doc_tp += len(docs & exp["docs"])
        doc_fp += len(docs - exp["docs"])
        doc_fn += len(exp["docs"] - docs)
    extra_rows = [pid for pid, k in real_of.items() if k not in expected]       # staff / unmatched rows
    for pid in extra_rows:
        for t in people[pid]["types"]:
            fp[t] += 1
        doc_fp += len(people[pid]["docs"])

    cells = len(expected) + len(extra_rows)          # (person, type) cells per type
    print(f"\nFLAGS BY PII TYPE   (person, type cells: {cells} per type)")
    print(f"  {'type':18} {'expected':>8} {'found':>6} {'TP':>5} {'FP':>4} {'FN':>4} "
          f"{'precision':>10} {'recall':>8} {'F1':>7} {'accuracy':>9}")
    report["flags"] = {}
    for t in PII_TYPES:
        p, r = ratio(tp[t], tp[t] + fp[t]), ratio(tp[t], tp[t] + fn[t])
        f1 = round(2 * p * r / (p + r), 4) if p and r else None
        acc = ratio(cells - fp[t] - fn[t], cells)
        report["flags"][t] = {"tp": tp[t], "fp": fp[t], "fn": fn[t], "precision": p, "recall": r, "f1": f1,
                              "accuracy": acc}
        print(f"  {t:18} {tp[t] + fn[t]:8} {tp[t] + fp[t]:6} {tp[t]:5} {fp[t]:4} {fn[t]:4} "
              f"{pct(tp[t], tp[t] + fp[t]):>10} {pct(tp[t], tp[t] + fn[t]):>8} "
              f"{(f'{100 * f1:5.1f}%' if f1 else '    -'):>7} {pct(cells - fp[t] - fn[t], cells):>9}")
    TP, FP, FN = sum(tp.values()), sum(fp.values()), sum(fn.values())
    total_cells = cells * len(PII_TYPES)
    print(f"  {'ALL':18} {TP + FN:8} {TP + FP:6} {TP:5} {FP:4} {FN:4} {pct(TP, TP + FP):>10} "
          f"{pct(TP, TP + FN):>8} {'':>7} {pct(total_cells - FP - FN, total_cells):>9}")
    report["flags_all"] = {"tp": TP, "fp": FP, "fn": FN, "precision": ratio(TP, TP + FP),
                           "recall": ratio(TP, TP + FN), "accuracy": ratio(total_cells - FP - FN, total_cells)}

    print(f"\nDOCUMENTS (person, document pairs)   precision {pct(doc_tp, doc_tp + doc_fp)}   "
          f"recall {pct(doc_tp, doc_tp + doc_fn)}   (TP {doc_tp}, FP {doc_fp}, FN {doc_fn})")
    report["documents"] = {"tp": doc_tp, "fp": doc_fp, "fn": doc_fn,
                           "precision": ratio(doc_tp, doc_tp + doc_fp), "recall": ratio(doc_tp, doc_tp + doc_fn)}

    # ── Edge cases ──
    by_kind, failures = defaultdict(lambda: [0, 0]), []
    for case in cases:
        ids, kind, want = case["person_ids"], case["kind"], case["expected_outcome"]
        rows = {k: key_to_ours[k] for k in ids}
        if want == "merge":
            ok = len(rows[ids[0]]) == 1
            detail = " | ".join(show(r) for r in rows[ids[0]]) or "not found"
        elif want == "keep_separate":
            a, b = rows[ids[0]], rows[ids[1]]
            ok = bool(a) and bool(b) and not set(a) & set(b)
            detail = f"{' | '.join(map(show, a)) or 'not found'}  vs  {' | '.join(map(show, b)) or 'not found'}"
        elif want == "review":
            involved = set().union(*(set(rows[k]) for k in ids))
            ok = any(people[r]["review"] for r in involved)
            merged = len(ids) > 1 and bool(set(rows[ids[0]]) & set(rows[ids[1]]))
            detail = ("MERGED into one row, " if merged else "") + " | ".join(map(show, involved))
        elif want == "extract_all":
            doc = case["doc_ids"][0]
            hit = [k for k in ids if any(doc in people[r]["docs"] for r in rows[k])]
            ok = len(hit) == len(ids)
            detail = f"{len(hit)}/{len(ids)} people found in {doc}"
        else:                                       # deduplicate: the attachment counts once per person
            hit = sum(any(d in people[r]["docs"] for r in rows[k] for d in case["doc_ids"]) for k in ids)
            ok = hit == len(ids)
            detail = f"{hit}/{len(ids)} people linked to the attachment (counted once by SHA-256)"
        by_kind[kind][0] += ok
        by_kind[kind][1] += 1
        if not ok:
            failures.append(f"{kind:22} {want:14} {detail}")

    passed = sum(p for p, _ in by_kind.values())
    print(f"\nEDGE CASES   {passed}/{len(cases)} passed")
    for kind, (p, n) in sorted(by_kind.items()):
        print(f"  {kind:24} {p:3}/{n:<3} {'' if p == n else '←'}")
    if failures:
        print("  failed:")
        show_list(failures, indent="    ")
    report["edge_cases"] = {"passed": passed, "total": len(cases),
                            "by_kind": {k: {"passed": p, "total": n} for k, (p, n) in by_kind.items()},
                            "failures": failures}

    # ── LLM usage ──
    if usage:
        print("\nLLM USAGE (all logged calls, by config and model)")
        print(f"  {'config':16} {'model':28} {'calls':>6} {'tokens in':>11} {'tokens out':>11} {'errors':>7}")
        for config, model, calls, t_in, t_out, errors in usage:
            print(f"  {config:16} {model:28} {calls:6} {t_in:11,} {t_out:11,} {errors:7}")
        report["llm_usage"] = [{"config": c, "model": m, "calls": n, "input_tokens": i, "output_tokens": o,
                                "errors": e} for c, m, n, i, o, e in usage]

    out_dir = BACKEND / "reports"
    out_dir.mkdir(exist_ok=True)
    out_file = out_dir / f"score_{datetime.now():%Y%m%d_%H%M}.json"
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nReport saved: {out_file}")


if __name__ == "__main__":
    main()