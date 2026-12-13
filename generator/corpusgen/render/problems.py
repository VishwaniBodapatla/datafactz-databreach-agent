"""problems.py — break files on purpose, AFTER they were rendered normally.

  password_protected  -> already encrypted by pdf.py (needs the password at render time)
  corrupt             -> keep the first 40% of the bytes and scramble the header
  zero_byte           -> empty file
  wrong_extension     -> bytes untouched; the planner already gave it the wrong extension
  spreadsheet_image   -> already drawn as a photo by image.py
"""

from corpusgen.models import DocSpec, ProblemKind


def apply_problem(doc: DocSpec, data: bytes) -> bytes:
    if doc.problem == ProblemKind.ZERO_BYTE:
        return b""
    if doc.problem == ProblemKind.CORRUPT:
        cut = data[: max(64, int(len(data) * 0.4))]
        return b"\x00\xff\x13\x37" + cut[4:]        # damaged magic bytes + truncated body
    return data
