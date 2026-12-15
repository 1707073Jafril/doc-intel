import io
from collections.abc import Iterable

import cv2
import numpy as np
import pymupdf

from app.core.errors import CorruptedFile
from app.db.models.enums import PageMethod
from app.pipeline.ocr import OcrEngine
from app.pipeline.types import PageText

pymupdf.TOOLS.mupdf_display_errors(False)


def open_pdf(data: bytes) -> pymupdf.Document:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except (pymupdf.FileDataError, RuntimeError) as exc:
        raise CorruptedFile(f"Cannot open PDF: {exc}") from exc
    if doc.needs_pass and not doc.authenticate(""):
        doc.close()
        raise CorruptedFile("PDF is password protected")
    if doc.page_count == 0:
        doc.close()
        raise CorruptedFile("PDF has no pages")
    return doc


def count_pages(data: bytes) -> int:
    with open_pdf(data) as doc:
        return doc.page_count


def extract_pages(
    data: bytes,
    page_numbers: Iterable[int] | None,
    ocr: OcrEngine,
    *,
    dpi: int = 300,
    min_chars: int = 40,
) -> list[PageText]:
    """Extract text for the given 1-based page numbers, OCR-ing only pages without a text layer."""
    with open_pdf(data) as doc:
        numbers = list(page_numbers) if page_numbers is not None else range(1, doc.page_count + 1)
        plumber = _Plumber(data)
        try:
            return [_extract_page(doc, n, ocr, dpi, min_chars, plumber) for n in numbers]
        finally:
            plumber.close()


def _extract_page(
    doc: pymupdf.Document,
    number: int,
    ocr: OcrEngine,
    dpi: int,
    min_chars: int,
    plumber: "_Plumber",
) -> PageText:
    try:
        page = doc.load_page(number - 1)
        text = page.get_text("text", sort=True).strip()
    except Exception:  # a single broken page shouldn't sink the whole document
        return PageText(number, "", PageMethod.OCR, ocr_confidence=0.0)

    if len(text) >= min_chars:
        return PageText(
            number, text, PageMethod.DIGITAL, tables=_ruled_tables(plumber, page, number)
        )

    image = _embedded_scan(doc, page)
    if image is None:
        pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
        image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    result = ocr.recognize(image)
    return PageText(number, result.text, PageMethod.OCR, ocr_confidence=result.confidence)


def _embedded_scan(doc: pymupdf.Document, page: pymupdf.Page) -> np.ndarray | None:
    """If the page is one full-page scan, decode that image at its native resolution.

    Re-rendering a 150 dpi scan at 300 dpi only interpolates pixels: it makes OCR slower
    and slightly less accurate than reading the original bitmap.
    """
    images = page.get_images(full=True)
    if len(images) != 1:
        return None
    xref = images[0][0]
    rects = page.get_image_rects(xref)
    if not rects or rects[0].get_area() < 0.8 * page.rect.get_area():
        return None
    try:
        raw = doc.extract_image(xref)["image"]
    except Exception:
        return None
    decoded = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE)
    return decoded if decoded is not None and decoded.size else None


class _Plumber:
    """Opens pdfplumber on the document once, and only if some page actually needs it."""

    def __init__(self, data: bytes):
        self._data = data
        self._pdf = None
        self._failed = False

    def tables(self, number: int) -> list[list[list[str]]]:
        try:
            if self._pdf is None and not self._failed:
                import pdfplumber

                self._pdf = pdfplumber.open(io.BytesIO(self._data))
            if self._pdf is None:
                return []
            raw = self._pdf.pages[number - 1].extract_tables()
        except Exception:  # tables are an optional enrichment; never fail the page over them
            self._failed = True
            return []
        tables = [[[(c or "").strip() for c in row] for row in t] for t in raw]
        return [t for t in tables if len(t) >= 2]

    def close(self) -> None:
        if self._pdf is not None:
            self._pdf.close()


def _ruled_tables(plumber: _Plumber, page: pymupdf.Page, number: int) -> list[list[list[str]]]:
    """Tables drawn with ruling lines. pdfplumber is far slower than PyMuPDF, so pages with no
    vector drawings (plain-text invoices, the common case) never reach it."""
    try:
        if not page.get_drawings():
            return []
    except Exception:
        return []
    return plumber.tables(number)


def attach_tables(data: bytes, pages: list[PageText]) -> None:
    """Fill `tables` on digital pages. Used when pages were rebuilt from the database, which
    does not store tables."""
    digital = [p for p in pages if p.method == PageMethod.DIGITAL]
    if not digital:
        return
    plumber = _Plumber(data)
    try:
        with open_pdf(data) as doc:
            for page in digital:
                try:
                    page.tables = _ruled_tables(
                        plumber, doc.load_page(page.page_number - 1), page.page_number
                    )
                except Exception:
                    page.tables = []
    finally:
        plumber.close()
