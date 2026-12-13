"""cli.py — the commands you type.

  python -m corpusgen generate --config corpus.dev.yaml --out out_dev
  python -m corpusgen verify   --config corpus.dev.yaml --out out_dev
  python -m corpusgen check-determinism --config corpus.dev.yaml
"""

import argparse
import hashlib
import shutil
import sys
import tempfile
from pathlib import Path

from corpusgen.config import load_config


def generate(config_path: Path, out_dir: Path) -> dict:
    from corpusgen.manifest import write_manifest
    from corpusgen.plan.planner import build_plan
    from corpusgen.render.base import RenderContext, render_doc
    from corpusgen.scenarios import build_scenarios
    from corpusgen.world.build import build_world

    config = load_config(config_path)
    people, staff = build_world(config)                      # Stage 1
    scen = build_scenarios(config, people, staff)            # Stage 2
    plan = build_plan(config, scen, staff)                   # Stage 3

    if out_dir.exists():
        shutil.rmtree(out_dir)                               # always start clean
    corpus = out_dir / "corpus"
    ctx = RenderContext(config=config, docs_by_id={d.doc_id: d for d in plan.docs})
    for doc in plan.docs:                                    # Stage 4
        data = render_doc(doc, ctx)
        doc.sha256 = hashlib.sha256(data).hexdigest()
        if not doc.parent_ids:                               # attachments live inside emails
            path = corpus / doc.path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    return write_manifest(out_dir, plan, config, config_path)


def tree_hashes(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="corpusgen", description="Synthetic breach-dump generator")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("generate", "verify", "check-determinism"):
        p = sub.add_parser(name)
        p.add_argument("--config", type=Path, default=Path("corpus.yaml"))
        if name != "check-determinism":
            p.add_argument("--out", type=Path, default=Path("out"))
    args = ap.parse_args(argv)

    if args.cmd == "generate":
        header = generate(args.config, args.out)
        c = header["counts"]
        print(f"Generated {c['top_level_files']} files (+{c['attachments']} attachments) in {args.out / 'corpus'}")
        print(f"  {c['individuals']} people, {c['plants']} planted values, {c['traps']} traps, {c['edge_cases']} edge cases")
        print(f"  answer key: {args.out / 'manifest'}")
        return 0

    if args.cmd == "verify":
        from corpusgen.verify import verify
        ok, messages = verify(args.out, load_config(args.config))
        for msg in messages:
            print(("  " if ok else "  ") + msg)
        print("VERIFY PASSED" if ok else "VERIFY FAILED")
        return 0 if ok else 1

    if args.cmd == "check-determinism":
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            generate(args.config, a)
            generate(args.config, b)
            ha, hb = tree_hashes(a), tree_hashes(b)
        diff = [k for k in sorted(set(ha) | set(hb)) if ha.get(k) != hb.get(k)]
        print(f"{len(ha)} files compared; {len(diff)} differ")
        for k in diff[:20]:
            print("  DIFFERS:", k)
        print("DETERMINISTIC" if not diff else "NOT DETERMINISTIC")
        return 0 if not diff else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
