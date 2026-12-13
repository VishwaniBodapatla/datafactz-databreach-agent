"""sheet.py — parsers for Excel (.xlsx) and CSV files.

One segment per data row. Each value is written next to its column header
("SSN: 318 62 3152 | Date of Birth: 14-Jun-1972"), because the header often
decides what a value is. Empty cells are skipped.
"""

import csv
import io

from openpyxl import load_workbook

from app.parsers.base import ParsedDocument, ParseStatus, Segment, SegmentKind
from app.parsers.text import decode

from app.parsers.tables import row_segments

def parse_xlsx(data: bytes, doc_path: str, sha256: str) -> ParsedDocument:
    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as error:                       # corrupt, encrypted or not really Excel
        return ParsedDocument(doc_path=doc_path, detected_type="xlsx", sha256=sha256,
                              status=ParseStatus.QUARANTINED, note=f"cannot open workbook: {error}")
    segments = []
    for sheet in workbook.worksheets:                # every sheet, including hidden ones
        prefix = f"{sheet.title} " + ("(hidden) " if sheet.sheet_state != "visible" else "")
        segments += row_segments(sheet.iter_rows(values_only=True), prefix)
    workbook.close()
    return ParsedDocument(doc_path=doc_path, detected_type="xlsx", sha256=sha256, segments=segments)


def parse_csv(data: bytes, doc_path: str, sha256: str) -> ParsedDocument:
    text = decode(data)
    try:
        dialect = csv.Sniffer().sniff(text[:5000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel                          # fall back to normal comma-separated
    rows = list(csv.reader(io.StringIO(text), dialect))
    segments = row_segments(rows, "")
    return ParsedDocument(doc_path=doc_path, detected_type="csv", sha256=sha256, segments=segments)