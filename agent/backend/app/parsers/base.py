"""base.py — the common shape every parser returns.

No parsing happens here. This file only defines the "form" that every parser
(PDF, Word, Excel, CSV, email, HTML, TXT, OCR) must fill in, so the steps after
parsing (finding PII, the LLM, saving evidence) are written once for all formats.
"""

from enum import Enum

from pydantic import BaseModel, Field


class ParseStatus(str, Enum):
    OK = "ok"                    # text extracted normally
    NEEDS_OCR = "needs_ocr"      # no text layer (scan / image): send to OCR
    QUARANTINED = "quarantined"  # can't be read: locked, corrupt, empty, unknown
    
class SegmentKind(str, Enum):
    PARAGRAPH = "paragraph"          # running text (letters, notes, email body)
    TABLE_ROW = "table_row"          # one row of a table or spreadsheet
    EMAIL_HEADER = "email_header"    # From / To / Subject / Date
    OCR_TEXT = "ocr_text"            # text read from an image by OCR
    
class Segment(BaseModel):
    """One piece of text plus WHERE it came from. Evidence points to segments."""
    text: str                                   # "SSN: 318 62 3152"
    location: str                               # "page 2" / "Sheet1 row 14" / "email body"
    kind: SegmentKind = SegmentKind.PARAGRAPH
    headers: list[str] | None = None            # column names, for spreadsheet rows
    attachment: str | None = None               # e.g. "claims_batch_0100.xlsx" if inside an email

    
class ParsedDocument(BaseModel):
    doc_path: str
    detected_type: str
    sha256: str
    status: ParseStatus = ParseStatus.OK
    note: str | None = None
    ocr_pages: list[int] = Field(default_factory=list)
    attachments: list["ParsedDocument"] = Field(default_factory=list)
    segments: list[Segment] = Field(default_factory=list)

    def full_text(self) -> str:
        return "\n".join(s.text for s in self.segments)


ParsedDocument.model_rebuild()