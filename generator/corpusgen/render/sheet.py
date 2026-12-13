"""sheet.py — XLSX (openpyxl) and CSV exports.

Spreadsheets only keep tables (exports have no prose). Each PII plant gets
a precise locator: "Sheet1!C14" for XLSX, "row 14, column 3" for CSV.
"""

import csv
import io

from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from corpusgen.models import DocSpec
from corpusgen.render.base import RenderContext, normalize_zip, renderer


def _rows(doc: DocSpec) -> list[list[str]]:
    rows: list[list[str]] = []
    for block in doc.blocks:
        if block.kind == "table":
            rows.append(block.header)
            rows.extend(block.rows)
    return rows


def _locate(doc: DocSpec, rows: list[list[str]], fmt) -> None:
    """Find each plant's cell: the first not-yet-used cell holding its surface text.
    Exact cell matches are looked up in an index (fast even for thousands of rows);
    text inside free-text cells falls back to a scan."""
    exact: dict[str, list[tuple[int, int]]] = {}
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            exact.setdefault(value, []).append((r, c))
    used: set[tuple[int, int]] = set()
    for p in doc.plants:
        spot = next((rc for rc in exact.get(p.surface, []) if rc not in used), None)
        if spot is None:
            spot = next(((r, c) for r, row in enumerate(rows) for c, v in enumerate(row)
                         if (r, c) not in used and p.surface in v), None)
        if spot is not None:
            used.add(spot)
            p.locator = fmt(spot[0] + 1, spot[1] + 1)


@renderer("xlsx")
def render_xlsx(doc: DocSpec, ctx: RenderContext) -> bytes:
    rows = _rows(doc)
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    for row in rows:
        ws.append(row)
    wb.properties.creator = wb.properties.lastModifiedBy = "Northwind Meridian"
    wb.properties.created = wb.properties.modified = ctx.fixed_time
    _locate(doc, rows, lambda r, c: f"Sheet1!{get_column_letter(c)}{r}")
    out = io.BytesIO()
    wb.save(out)
    return normalize_zip(out.getvalue(), ctx.fixed_time)


@renderer("csv")
def render_csv(doc: DocSpec, ctx: RenderContext) -> bytes:
    rows = _rows(doc)
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    _locate(doc, rows, lambda r, c: f"row {r}, column {c}")
    return out.getvalue().encode("utf-8")
