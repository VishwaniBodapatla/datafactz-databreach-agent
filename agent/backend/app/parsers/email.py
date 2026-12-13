"""email.py — parser for email files (.eml).

  * headers -> one segment ("email header")
  * body    -> segments per paragraph; quoted earlier messages are kept separate,
               with their level in the location ("quoted message, level 2")
  * attachments -> each one parsed by the matching parser and returned as its own
                   ParsedDocument (with its own sha256, so duplicates can be spotted)

The parser for attachments is passed in (parse_attachment), so this file doesn't
need to know about every other parser. The router will provide it.
"""

import hashlib
import re
from email import policy
from email.parser import BytesParser
from typing import Callable

from app.parsers.base import ParsedDocument, ParseStatus, Segment, SegmentKind
from app.parsers.text import parse_html

HEADER_FIELDS = ("From", "To", "Cc", "Subject", "Date")


def _body_segments(body: str) -> list[Segment]:
    """Split the body into paragraphs, grouped by quote level ('>' count)."""
    segments, block, block_level = [], [], 0

    def flush():
        if block:
            where = "email body" if block_level == 0 else f"quoted message, level {block_level}"
            segments.append(Segment(text="\n".join(block), location=where))

    for line in body.splitlines():
        marker = re.match(r"^((?:>\s?)*)", line).group(1)
        level = marker.count(">")
        text = line[len(marker):].strip()
        if not text or level != block_level:      # blank line or a new quote level ends the paragraph
            flush()
            block, block_level = [], level
        if text:
            block.append(text)
    flush()
    return segments


def parse_eml(data: bytes, doc_path: str, sha256: str,
              parse_attachment: Callable[[bytes, str], ParsedDocument] | None = None) -> ParsedDocument:
    try:
        message = BytesParser(policy=policy.default).parsebytes(data)
    except Exception as error:
        return ParsedDocument(doc_path=doc_path, detected_type="eml", sha256=sha256,
                              status=ParseStatus.QUARANTINED, note=f"cannot read email: {error}")

    # 1. Headers
    header_lines = [f"{name}: {message[name]}" for name in HEADER_FIELDS if message[name]]
    segments = [Segment(text="\n".join(header_lines), location="email header",
                        kind=SegmentKind.EMAIL_HEADER)] if header_lines else []

    # 2. Body: plain text if available, otherwise the HTML version with tags removed
    body_part = message.get_body(preferencelist=("plain", "html"))
    if body_part is not None:
        content = body_part.get_content()
        if body_part.get_content_subtype() == "html":
            html_doc = parse_html(content.encode("utf-8"), doc_path, sha256)
            segments += [s.model_copy(update={"location": "email body"}) for s in html_doc.segments]
        else:
            segments += _body_segments(content)

    # 3. Attachments: each parsed separately, with its own hash
    attachments = []
    for part in message.iter_attachments():
        name = part.get_filename() or "unnamed attachment"
        raw = part.get_content()
        if hasattr(raw, "as_bytes"):            # an attached email (message/rfc822)
            raw = raw.as_bytes()
        elif isinstance(raw, str):              # a text attachment (e.g. CSV)
            raw = raw.encode("utf-8")
        attachment_path = f"{doc_path} > {name}"
        if parse_attachment is None:
            attachments.append(ParsedDocument(
                doc_path=attachment_path, detected_type="unknown",
                sha256=hashlib.sha256(raw).hexdigest(),
                status=ParseStatus.QUARANTINED, note="no attachment parser provided"))
        else:
            parsed = parse_attachment(raw, attachment_path)
            for segment in parsed.segments:
                segment.attachment = name
            attachments.append(parsed)

    return ParsedDocument(doc_path=doc_path, detected_type="eml", sha256=sha256,
                          segments=segments, attachments=attachments)