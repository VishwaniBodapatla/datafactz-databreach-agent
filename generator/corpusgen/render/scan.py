"""scan.py — image-only PDFs that look scanned. There is NO text layer:
a breach system has to OCR the pixels to find anything.

Damage level comes from doc.scan_difficulty (clean / medium / hard), which is
recorded in the manifest so you can report OCR accuracy per level.
"""

import io

from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from corpusgen.models import DocSpec
from corpusgen.render.base import RenderContext, renderer
from corpusgen.render.image import degrade, draw_pages


@renderer("scanned_pdf")
def render_scan(doc: DocSpec, ctx: RenderContext) -> bytes:
    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=letter, invariant=1, pageCompression=0)
    for n, page in enumerate(draw_pages(doc)):
        page = degrade(page, doc.scan_difficulty or "clean", ctx.config.seed, f"{doc.doc_id}:page{n}")
        # Embed each page as a JPEG: reportlab copies JPEG bytes into the PDF as-is,
        # so no machine-specific compression is involved.
        jpeg = io.BytesIO()
        page.save(jpeg, "JPEG", quality=85)
        jpeg.seek(0)
        c.drawImage(ImageReader(jpeg), 0, 0, width=letter[0], height=letter[1])
        c.showPage()
    c.save()
    return out.getvalue()
