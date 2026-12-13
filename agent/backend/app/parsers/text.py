"""text.py — parsers for plain text (.txt) and web pages (.html).

Both return a ParsedDocument (see base.py). Only the Python standard library is used.
"""

from html.parser import HTMLParser

from app.parsers.base import ParsedDocument, ParseStatus, Segment, SegmentKind
from app.parsers.tables import row_segments

def decode(data: bytes) -> str:
    """Bytes -> text. UTF-8 first; Windows-1252 as a fallback for older files."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")

# ---- TXT -----------------------------------------------------------------------------

def parse_txt(data: bytes, doc_path: str, sha256: str) -> ParsedDocument:
    """One segment per paragraph (lines separated by a blank line).
    Location = the line numbers, so evidence can say 'lines 12-14'."""
    lines = decode(data).splitlines()
    segments, block, start = [], [], 1

    for number, line in enumerate(lines + [""], 1):      # extra "" closes the last paragraph
        if line.strip():
            if not block:
                start = number
            block.append(line)
        elif block:
            end = number - 1
            where = f"line {start}" if start == end else f"lines {start}-{end}"
            segments.append(Segment(text="\n".join(block), location=where))
            block = []

    return ParsedDocument(doc_path=doc_path, detected_type="txt", sha256=sha256, segments=segments)

class _HtmlCollector(HTMLParser):
    """Walks the HTML and collects visible text: paragraphs/headings as blocks,
    and whole tables (as lists of rows). Scripts and styles are ignored."""
    BLOCKS = {"p", "h1", "h2", "h3", "h4", "li", "title", "div"}

    def __init__(self):
        super().__init__()
        self.items = []            # ("block", text) or ("table", rows)
        self.buffer, self.cells, self.table, self.skip = [], [], None, 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag == "br":
            self.buffer.append("\n")
        elif tag == "table":
            self.table = []

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip -= 1
        elif tag in ("td", "th"):
            self.cells.append("".join(self.buffer).strip())
            self.buffer = []
        elif tag == "tr":
            if self.table is not None and any(self.cells):
                self.table.append(self.cells)
            self.cells = []
        elif tag == "table":
            if self.table:
                self.items.append(("table", self.table))
            self.table = None
        elif tag in self.BLOCKS:
            text = "".join(self.buffer).strip()
            if text:
                self.items.append(("block", text))
            self.buffer = []

    def handle_data(self, data):
        if not self.skip:
            self.buffer.append(data)


def parse_html(data: bytes, doc_path: str, sha256: str) -> ParsedDocument:
    collector = _HtmlCollector()
    collector.feed(decode(data))
    segments, blocks, tables = [], 0, 0
    for kind, content in collector.items:
        if kind == "table":
            tables += 1
            segments += row_segments(content, f"table {tables} ")
        else:
            blocks += 1
            segments.append(Segment(text=content, location=f"paragraph {blocks}"))

    status = ParseStatus.OK if segments else ParseStatus.QUARANTINED
    note = None if segments else "no visible text found"
    return ParsedDocument(doc_path=doc_path, detected_type="html", sha256=sha256,
                          status=status, note=note, segments=segments)