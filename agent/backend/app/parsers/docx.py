"""docx.py — parser for Word documents (.docx).

Walks the document body in reading order, so paragraphs and tables keep their
real sequence. Tables reuse the spreadsheet logic (headers + 'Header: value').
Headers and footers are read too: names and addresses often sit there.
"""

import io

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.parsers.base import ParsedDocument, ParseStatus, Segment
from app.parsers.tables import row_segments

def parse_docx(data: bytes, doc_path: str, sha256: str) -> ParsedDocument:
    try:
        document = Document(io.BytesIO(data))
    except Exception as error:                      # corrupt, encrypted or not really Word
        return ParsedDocument(doc_path=doc_path, detected_type="docx", sha256=sha256,
                              status=ParseStatus.QUARANTINED, note=f"cannot open document: {error}")

    segments, paragraph_no, table_no = [], 0, 0

    # Body, in reading order: each child is either a paragraph (<w:p>) or a table (<w:tbl>).
    for child in document.element.body.iterchildren():
        if child.tag.endswith("}p"):
            text = Paragraph(child, document).text.strip()
            if text:
                paragraph_no += 1
                segments.append(Segment(text=text, location=f"paragraph {paragraph_no}"))
        elif child.tag.endswith("}tbl"):
            table_no += 1
            table = Table(child, document)
            rows = [[cell.text for cell in row.cells] for row in table.rows]
            segments += row_segments(rows, f"table {table_no} ")

    # Page headers and footers (letterheads, "Confidential - John Smith", etc.).
    for number, section in enumerate(document.sections, 1):
        for where, part in (("header", section.header), ("footer", section.footer)):
            text = "\n".join(p.text for p in part.paragraphs).strip()
            if text:
                segments.append(Segment(text=text, location=f"{where} (section {number})"))

    return ParsedDocument(doc_path=doc_path, detected_type="docx", sha256=sha256, segments=segments)