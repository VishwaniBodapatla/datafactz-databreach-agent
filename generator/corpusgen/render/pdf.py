"""pdf.py — digital (text) PDFs with reportlab.

invariant=1 tells reportlab not to write the current time or a random ID,
so the same DocSpec always produces the same bytes.
Password-protected docs are encrypted here (the password is in the manifest).
"""

import io
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from corpusgen.models import DocSpec, ProblemKind
from corpusgen.render.base import RenderContext, renderer

STYLES = getSampleStyleSheet()


def _p(text: str, style: str = "Normal") -> Paragraph:
    return Paragraph(escape(text).replace("\n", "<br/>"), STYLES[style])


@renderer("pdf")
def render_pdf(doc: DocSpec, ctx: RenderContext) -> bytes:
    story = []
    for block in doc.blocks:
        if block.kind == "heading":
            story.append(_p(block.text, "Heading2"))
        elif block.kind == "table":
            data = [[_p(h) for h in block.header]] + [[_p(c) for c in row] for row in block.rows]
            table = Table(data, repeatRows=1)
            table.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]))
            story.append(table)
        else:
            story.append(_p(block.text))
        story.append(Spacer(1, 8))

    encrypt = None
    if doc.problem == ProblemKind.PASSWORD_PROTECTED:
        encrypt = StandardEncryption(doc.password, canPrint=1)
    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=letter, title=doc.title, author="Northwind Meridian",
                      invariant=1, pageCompression=0, encrypt=encrypt).build(story or [Spacer(1, 1)])
    return out.getvalue()
