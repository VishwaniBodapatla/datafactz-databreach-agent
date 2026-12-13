"""ocr.py — read text from pictures: scanned PDF pages and image files (.png/.jpg).

Tesseract reads every page first (run_ocr). If its confidence is below
VISION_THRESHOLD, the page is sent to the vision model instead (read_page).
Everything else in this file calls read_page, never the engines directly.
"""

import io
import os

import pypdfium2 as pdfium
import pytesseract
from PIL import Image

from app.parsers.base import ParsedDocument, ParseStatus, Segment, SegmentKind
from app.parsers.vision import vision_available, vision_ocr

if os.getenv("TESSERACT_CMD"):
    pytesseract.pytesseract.tesseract_cmd = os.environ["TESSERACT_CMD"]

RENDER_DPI = 300          # scans are read at 300 dpi: sharper image = fewer OCR mistakes
VISION_THRESHOLD = float(os.getenv("VISION_THRESHOLD", "80"))


def run_ocr(image: Image.Image) -> tuple[str, float]:
    """The ONLY place that talks to Tesseract. Returns (text, average confidence 0-100)."""
    data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
    confidences = [float(c) for c, w in zip(data["conf"], data["text"]) if w.strip() and float(c) >= 0]
    text = pytesseract.image_to_string(image)
    return text, (sum(confidences) / len(confidences) if confidences else 0.0)


def read_page(image: Image.Image) -> tuple[str, float, str]:
    """Tesseract first; if its confidence is low, ask the vision model.
    Returns (text, tesseract_confidence, engine_used)."""
    text, conf = run_ocr(image)
    if conf >= VISION_THRESHOLD or not vision_available():
        return text, conf, "tesseract"
    try:
        vision_text, provider = vision_ocr(image)
        return vision_text, conf, f"vision ({provider})"
    except Exception as e:                       # rate limit, no internet... keep Tesseract text
        return text, conf, f"tesseract (vision failed: {type(e).__name__})"


def _segments_from_text(text: str, location: str) -> list[Segment]:
    """OCR text -> one segment per paragraph (blank line = new paragraph)."""
    blocks = [b.strip() for b in text.split("\n\n") if b.strip()]
    return [Segment(text=b, location=location, kind=SegmentKind.OCR_TEXT) for b in blocks]


def parse_image(data: bytes, doc_path: str, sha256: str, detected_type: str = "png") -> ParsedDocument:
    """Image files (.png, .jpg): always OCR."""
    try:
        image = Image.open(io.BytesIO(data)).convert("L")       # grayscale reads better
    except Exception as error:
        return ParsedDocument(doc_path=doc_path, detected_type=detected_type, sha256=sha256,
                              status=ParseStatus.QUARANTINED, note=f"cannot open image: {error}")
    text, confidence, engine = read_page(image)
    segments = _segments_from_text(text, "image (OCR)")
    return ParsedDocument(doc_path=doc_path, detected_type=detected_type, sha256=sha256,
                          segments=segments, note=f"OCR by {engine}, confidence {confidence:.0f}%")


def ocr_pdf_pages(data: bytes, document: ParsedDocument) -> ParsedDocument:
    """For a PDF the PDF parser marked: OCR only the pages listed in ocr_pages,
    add their text as segments, and set the status back to ok."""
    if not document.ocr_pages:
        return document
    pdf = pdfium.PdfDocument(data)
    confidences, engines = [], []
    for number in document.ocr_pages:
        image = pdf[number - 1].render(scale=RENDER_DPI / 72).to_pil().convert("L")
        text, confidence, engine = read_page(image)
        confidences.append(confidence)
        engines.append(engine)
        document.segments += _segments_from_text(text, f"page {number} (OCR)")
    pdf.close()
    average = sum(confidences) / len(confidences)
    return document.model_copy(update={
        "status": ParseStatus.OK,
        "note": f"OCR on pages {document.ocr_pages} by {sorted(set(engines))}, "
                f"average confidence {average:.0f}%",
    })