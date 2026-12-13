"""pdf.py — read a PDF page by page.

pypdf checks whether the file opens and whether it is password protected.
pdfplumber reads each page: tables become one segment per row (with headers),
and the text around the tables becomes a "page N" segment.
Pages with (almost) no text are listed in ocr_pages for the OCR step.
"""

import io

import pdfplumber
from pypdf import PdfReader

from app.parsers.base import ParsedDocument, ParseStatus, Segment
from app.parsers.tables import row_segments

MIN_TEXT_CHARS = 20   # fewer non-space characters than this = probably a scanned page


def _clean_cell(value):
    """Table cells can wrap onto several lines; join them into one line."""
    return None if value is None else " ".join(str(value).split())


def _outside(boxes):
    """Filter for page.filter(): keep only characters that are NOT inside a table."""
    def keep(obj):
        if "x0" not in obj or "top" not in obj:
            return True
        x = (obj["x0"] + obj["x1"]) / 2
        y = (obj["top"] + obj["bottom"]) / 2
        return not any(x0 <= x <= x1 and top <= y <= bottom for x0, top, x1, bottom in boxes)
    return keep


def parse_pdf(data: bytes, doc_path: str, sha256: str) -> ParsedDocument:
    def result(**kw):
        return ParsedDocument(doc_path=doc_path, detected_type="pdf", sha256=sha256, **kw)

    # 1. Can we open it? Is it locked?
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            return result(status=ParseStatus.QUARANTINED,
                          note="password protected: password required")
    except Exception as e:
        return result(status=ParseStatus.QUARANTINED, note=f"cannot open PDF: {e}")

    # 2. Read every page: tables first, then the remaining text.
    segments, ocr_pages = [], []
    try:
        with pdfplumber.open(io.BytesIO(data), password="") as pdf:
            for n, page in enumerate(pdf.pages, start=1):
                tables = page.find_tables()
                page_rows = []
                for t_no, table in enumerate(tables, start=1):
                    rows = [[_clean_cell(c) for c in row] for row in table.extract()]
                    page_rows += row_segments(rows, f"page {n} table {t_no} ")

                rest = page.filter(_outside([t.bbox for t in tables])) if tables else page
                text = (rest.extract_text() or "").strip()

                if len("".join(text.split())) < MIN_TEXT_CHARS and not page_rows:
                    ocr_pages.append(n)
                    continue
                if text:
                    segments.append(Segment(text=text, location=f"page {n}"))
                segments += page_rows
    except Exception as e:
        return result(status=ParseStatus.QUARANTINED, note=f"cannot read PDF pages: {e}")

    # 3. Decide the status.
    if ocr_pages and not segments:
        return result(status=ParseStatus.NEEDS_OCR, note="scanned PDF: no text layer",
                      ocr_pages=ocr_pages)
    return result(segments=segments, ocr_pages=ocr_pages)