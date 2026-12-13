"""Generate the dev corpus twice: every file and the whole answer key must be byte-identical."""
from pathlib import Path

from corpusgen.cli import generate, tree_hashes

ROOT = Path(__file__).resolve().parent.parent


def test_generate_twice_identical(tmp_path):
    generate(ROOT / "corpus.dev.yaml", tmp_path / "a")
    generate(ROOT / "corpus.dev.yaml", tmp_path / "b")
    a, b = tree_hashes(tmp_path / "a"), tree_hashes(tmp_path / "b")
    assert a.keys() == b.keys()
    assert [k for k in a if a[k] != b[k]] == []


def test_verify_passes(tmp_path):
    from corpusgen.config import load_config
    from corpusgen.verify import verify
    generate(ROOT / "corpus.dev.yaml", tmp_path / "out")
    ok, messages = verify(tmp_path / "out", load_config(ROOT / "corpus.dev.yaml"))
    assert ok, messages
