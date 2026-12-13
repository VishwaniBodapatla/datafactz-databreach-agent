"""image.py — draw a document as a picture, and PNG screenshots.

draw_page() is shared: scan.py uses it for scanned PDFs, this file uses it for PNGs.
A font file is bundled in corpusgen/assets so the pixels are identical on every OS.
"""

import io
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from corpusgen.models import DocSpec, ProblemKind
from corpusgen.render.base import RenderContext, renderer
from corpusgen.seeding import np_rng_for

FONT_PATH = Path(__file__).resolve().parent.parent / "assets" / "DejaVuSans.ttf"


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_PATH), size)


def draw_pages(doc: DocSpec, width: int = 1275, height: int = 1650) -> list[Image.Image]:
    """Letter pages at 150 dpi, black text on white. Tables get grid lines.
    Starts a new page when the text doesn't fit, so nothing is ever cut off
    (anything cut off would make the answer key wrong)."""
    body, head = _font(24), _font(32)
    x, top, bottom, line_h = 80, 80, height - 80, 34
    pages: list[Image.Image] = []
    d = None
    y = bottom + 1                                   # forces the first page to be created

    def room(needed: int) -> None:
        nonlocal d, y
        if y + needed > bottom:
            pages.append(Image.new("L", (width, height), 255))
            d = ImageDraw.Draw(pages[-1])
            y = top

    for block in doc.blocks:
        if block.kind == "heading":
            room(52)
            d.text((x, y), block.text, font=head, fill=0)
            y += 52
        elif block.kind == "table":
            rows = [block.header] + block.rows
            col_w = (width - 2 * x) // len(block.header)
            for row in rows:
                cell_lines = [textwrap.wrap(str(c).replace("\n", ", "), max(8, col_w // 13)) or [""]
                              for c in row]
                row_h = line_h * max(len(cl) for cl in cell_lines) + 10
                room(row_h)
                for c, lines in enumerate(cell_lines):
                    d.rectangle([x + c * col_w, y, x + (c + 1) * col_w, y + row_h], outline=110)
                    for i, line in enumerate(lines):
                        d.text((x + c * col_w + 8, y + 5 + i * line_h), line, font=body, fill=0)
                y += row_h
            y += 20
        else:
            for raw in (block.text or "").split("\n"):
                for line in textwrap.wrap(raw, 85) or [""]:
                    room(line_h)
                    d.text((x, y), line, font=body, fill=0)
                    y += line_h
            y += 16
    if not pages:
        pages.append(Image.new("L", (width, height), 255))
    return pages


def stack(pages: list[Image.Image]) -> Image.Image:
    """Put pages under each other in one tall image (a long screenshot)."""
    if len(pages) == 1:
        return pages[0]
    out = Image.new("L", (pages[0].width, sum(p.height for p in pages)), 255)
    y = 0
    for page in pages:
        out.paste(page, (0, y))
        y += page.height
    return out


def degrade(img: Image.Image, level: str, seed: int, name: str) -> Image.Image:
    """Make a clean page look scanned: tilt, blur, speckle noise, JPEG artifacts."""
    from PIL import ImageFilter
    rng = np_rng_for(seed, f"{name}:degrade")
    tilt = {"clean": 0.0, "medium": 0.8, "hard": 2.2}[level]
    blur = {"clean": 0.0, "medium": 0.7, "hard": 1.3}[level]
    noise = {"clean": 4, "medium": 14, "hard": 28}[level]
    quality = {"clean": 90, "medium": 55, "hard": 30}[level]

    if tilt:
        img = img.rotate(float(rng.uniform(-tilt, tilt)), expand=False, fillcolor=255,
                         resample=Image.Resampling.BICUBIC)
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(blur))
    import numpy as np
    arr = np.asarray(img, dtype=np.int16) + rng.normal(0, noise, (img.height, img.width)).astype(np.int16)
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="L")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return Image.open(io.BytesIO(buf.getvalue())).convert("L")


@renderer("png")
def render_png(doc: DocSpec, ctx: RenderContext) -> bytes:
    img = stack(draw_pages(doc, width=1400, height=1000))
    if doc.problem == ProblemKind.SPREADSHEET_IMAGE:
        # A phone photo of a printed spreadsheet: a bit tilted and noisy.
        img = degrade(img, "medium", ctx.config.seed, doc.doc_id)
    out = io.BytesIO()
    img.save(out, "PNG", compress_level=0)        # stored, not zlib-compressed: identical everywhere
    return out.getvalue()
