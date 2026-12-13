"""web.py — HTML pages and plain TXT files."""

from html import escape

from corpusgen.models import DocSpec
from corpusgen.render.base import RenderContext, renderer, text_lines


@renderer("html")
def render_html(doc: DocSpec, ctx: RenderContext) -> bytes:
    parts = ["<!DOCTYPE html>", "<html><head><meta charset=\"utf-8\">",
             f"<title>{escape(doc.title)}</title></head><body>"]
    for block in doc.blocks:
        if block.kind == "heading":
            parts.append(f"<h2>{escape(block.text)}</h2>")
        elif block.kind == "table":
            parts.append("<table border=\"1\">")
            parts.append("<tr>" + "".join(f"<th>{escape(h)}</th>" for h in block.header) + "</tr>")
            for row in block.rows:
                parts.append("<tr>" + "".join(f"<td>{escape(c).replace(chr(10), '<br>')}</td>"
                                              for c in row) + "</tr>")
            parts.append("</table>")
        else:
            parts.append(f"<p>{escape(block.text or '').replace(chr(10), '<br>')}</p>")
    parts.append("</body></html>")
    return "\n".join(parts).encode("utf-8")


@renderer("txt")
def render_txt(doc: DocSpec, ctx: RenderContext) -> bytes:
    return "\n".join(text_lines(doc)).encode("utf-8")
