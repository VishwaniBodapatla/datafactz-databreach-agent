"""base.py — shared rules for every renderer.

A renderer turns ONE DocSpec into the bytes of a real file.
    @renderer("pdf")
    def render_pdf(doc, ctx) -> bytes: ...

render_doc() picks the right renderer, then applies the doc's "problem"
(corrupt, zero-byte...) on top. Attachments are rendered once and cached,
so an attachment shared by three emails is byte-identical in all three.
"""

import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from corpusgen.config import Config
from corpusgen.models import DocSpec, Placement

RENDERERS: dict[str, Callable[[DocSpec, "RenderContext"], bytes]] = {}


def renderer(*file_types: str):
    """Decorator: register a function as the renderer for these file types."""
    def register(fn):
        for ft in file_types:
            RENDERERS[ft] = fn
        return fn
    return register


@dataclass
class RenderContext:
    config: Config
    docs_by_id: dict[str, DocSpec]
    cache: dict[str, bytes] = field(default_factory=dict)

    @property
    def fixed_time(self) -> datetime:
        return datetime.fromisoformat(self.config.fixed_timestamp)


# ---- helpers shared by several renderers ---------------------------------------------

def normalize_zip(data: bytes, when: datetime) -> bytes:
    """DOCX and XLSX are zip files, and zip stores a timestamp per entry.
    Rewrite every entry with the fixed time so reruns are byte-identical."""
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    stamp = when.strftime("%Y-%m-%dT%H:%M:%SZ")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as dst:
        for item in src.infolist():
            content = src.read(item.filename)
            if item.filename == "docProps/core.xml":
                # Some libraries (openpyxl) stamp "now" into created/modified at save time.
                text = content.decode("utf-8")
                text = re.sub(r"(<dcterms:(created|modified)[^>]*>)[^<]*(</dcterms:\2>)",
                              rf"\g<1>{stamp}\g<3>", text)
                content = text.encode("utf-8")
            info = zipfile.ZipInfo(item.filename, date_time=when.timetuple()[:6])
            info.compress_type = zipfile.ZIP_STORED     # no zlib: identical bytes on every machine
            info.external_attr = item.external_attr
            dst.writestr(info, content)
    return out.getvalue()


def text_lines(doc: DocSpec) -> list[str]:
    """All of a document's content as plain lines (used by TXT, EML bodies, images)."""
    lines: list[str] = []
    for block in doc.blocks:
        if block.kind == "table":
            lines.append(" | ".join(block.header or []))
            for row in block.rows or []:
                lines.append(" | ".join(cell.replace("\n", ", ") for cell in row))
        else:
            lines.extend((block.text or "").split("\n"))
        lines.append("")
    return lines


def default_locator(doc: DocSpec) -> None:
    """Give every plant a locator if its renderer didn't set a more precise one."""
    for p in doc.plants:
        if p.locator:
            continue
        if p.placement == Placement.HEADER:
            p.locator = "email header"
        elif doc.file_type in ("scanned_pdf", "png"):
            p.locator = "page 1 (image only)"
        else:
            p.locator = "body"


# ---- the one function the CLI calls ------------------------------------------------------

def render_doc(doc: DocSpec, ctx: RenderContext) -> bytes:
    if doc.doc_id in ctx.cache:
        return ctx.cache[doc.doc_id]
    # Importing these modules registers their renderers.
    from corpusgen.render import docx_, email_, image, pdf, problems, scan, sheet, web  # noqa: F401

    data = RENDERERS[doc.file_type](doc, ctx)
    data = problems.apply_problem(doc, data)
    default_locator(doc)
    ctx.cache[doc.doc_id] = data
    return data
