"""docx_.py — Word documents with python-docx.
(The underscore avoids clashing with the installed `docx` library.)"""

import io

from docx import Document

from corpusgen.models import DocSpec
from corpusgen.render.base import RenderContext, normalize_zip, renderer


@renderer("docx")
def render_docx(doc: DocSpec, ctx: RenderContext) -> bytes:
    d = Document()
    for block in doc.blocks:
        if block.kind == "heading":
            d.add_heading(block.text, level=2)
        elif block.kind == "table":
            table = d.add_table(rows=1, cols=len(block.header))
            table.style = "Table Grid"
            for cell, h in zip(table.rows[0].cells, block.header):
                cell.text = h
            for row in block.rows:
                for cell, value in zip(table.add_row().cells, row):
                    cell.text = value
        else:
            para = d.add_paragraph()
            for i, line in enumerate((block.text or "").split("\n")):
                run = para.add_run(line)
                if i < len((block.text or "").split("\n")) - 1:
                    run.add_break()

    props = d.core_properties
    props.title, props.author, props.last_modified_by = doc.title, "Northwind Meridian", "Northwind Meridian"
    props.created = props.modified = ctx.fixed_time
    props.revision = 1
    out = io.BytesIO()
    d.save(out)
    return normalize_zip(out.getvalue(), ctx.fixed_time)
