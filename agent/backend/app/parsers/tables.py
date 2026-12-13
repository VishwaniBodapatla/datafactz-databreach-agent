"""tables.py — turn any table (list of rows) into segments, one per data row.

Used by every parser that meets a table: spreadsheets, Word, HTML and PDF.
The first non-empty row is treated as the column headers, and each value is
written next to its header ("SSN: 318 62 3152 | DOB: 14-Jun-1972").
"""

from app.parsers.base import Segment, SegmentKind


def row_segments(rows, location_prefix: str = "") -> list[Segment]:
    rows = [[("" if v is None else str(v)).strip() for v in row] for row in rows]
    header_index = next((i for i, r in enumerate(rows) if any(r)), None)
    if header_index is None:
        return []
    headers = [h or f"Column {c + 1}" for c, h in enumerate(rows[header_index])]

    segments = []
    for i, row in enumerate(rows[header_index + 1:], start=header_index + 2):
        pairs = [f"{headers[c] if c < len(headers) else f'Column {c + 1}'}: {v}"
                 for c, v in enumerate(row) if v]
        if pairs:
            segments.append(Segment(text=" | ".join(pairs), location=f"{location_prefix}row {i}",
                                    kind=SegmentKind.TABLE_ROW, headers=headers))
    return segments