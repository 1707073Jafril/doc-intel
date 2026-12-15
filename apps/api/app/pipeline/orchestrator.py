"""Framework-free pipeline entry points.

Celery tasks call these step by step so they can persist progress; the evaluation harness and
tests call `process_bytes` to run everything in-process.
"""

import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal

from app.core.config import Settings, get_settings
from app.db.models.enums import FileKind
from app.pipeline.detect import confirm_xlsx, detect_file
from app.pipeline.extraction.extractor import InvoiceExtractor, get_extractor
from app.pipeline.extraction.segmenter import segment_pages
from app.pipeline.extraction.tabular import extract_from_sheet, line_items_from_tables
from app.pipeline.ingest import image as image_ingest
from app.pipeline.ingest import pdf as pdf_ingest
from app.pipeline.ingest import spreadsheet as sheet_ingest
from app.pipeline.ocr import OcrEngine, get_ocr_engine
from app.pipeline.types import DetectedFile, IngestResult
from app.pipeline.validation.rules import Issue, validate_invoice
from app.schemas.extraction import ExtractedInvoice

_LLM_CONCURRENCY = 4


def detect(data: bytes, filename: str) -> DetectedFile:
    detected = detect_file(data[:8192], filename)
    if detected.fmt == "xlsx":
        confirm_xlsx(data, filename)
    return detected


def ingest(
    data: bytes,
    detected: DetectedFile,
    *,
    page_numbers: Iterable[int] | None = None,
    ocr: OcrEngine | None = None,
    settings: Settings | None = None,
) -> IngestResult:
    settings = settings or get_settings()

    if detected.kind == FileKind.SPREADSHEET:
        sheets = sheet_ingest.read_sheets(data, detected.fmt)
        return IngestResult(sheet_ingest.sheets_to_pages(sheets), sheets, len(sheets))

    ocr = ocr or get_ocr_engine()
    if detected.kind == FileKind.IMAGE:
        pages = image_ingest.extract_image(data, ocr)
        return IngestResult(pages, page_count=len(pages))

    pages = pdf_ingest.extract_pages(
        data,
        page_numbers,
        ocr,
        dpi=settings.ocr_dpi,
        min_chars=settings.min_text_chars_per_page,
    )
    return IngestResult(pages, page_count=pdf_ingest.count_pages(data))


def extract_invoices(result: IngestResult, extractor: InvoiceExtractor) -> list[ExtractedInvoice]:
    invoices: list[ExtractedInvoice] = []
    unstructured = list(result.pages)

    if result.sheets:
        unstructured = []
        for page, sheet in zip(result.pages, result.sheets, strict=True):
            found = extract_from_sheet(sheet, page.page_number)
            if found:
                invoices.extend(found)
            else:
                unstructured.append(page)

    segments = segment_pages(unstructured)

    def run(segment) -> ExtractedInvoice:
        inv = extractor.extract(segment.text)
        inv.page_start, inv.page_end = segment.start, segment.end
        if not inv.line_items:  # fall back to ruled tables when the text route found no items
            tables = [t for page in segment.pages for t in page.tables]
            inv.line_items = line_items_from_tables(tables)
        return inv

    if extractor.llm and len(segments) > 1:
        with ThreadPoolExecutor(_LLM_CONCURRENCY) as pool:
            invoices.extend(pool.map(run, segments))
    else:
        invoices.extend(run(s) for s in segments)
    return invoices


@dataclass(slots=True)
class ProcessedDocument:
    detected: DetectedFile
    ingest: IngestResult
    invoices: list[ExtractedInvoice]
    issues: list[list[Issue]]
    timings_ms: dict[str, int] = field(default_factory=dict)


def process_bytes(
    data: bytes,
    filename: str,
    *,
    extractor: InvoiceExtractor | None = None,
    ocr: OcrEngine | None = None,
    settings: Settings | None = None,
) -> ProcessedDocument:
    settings = settings or get_settings()
    extractor = extractor or get_extractor()
    timings: dict[str, int] = {}

    t0 = time.perf_counter()
    detected = detect(data, filename)
    result = ingest(data, detected, ocr=ocr, settings=settings)
    timings["ingest"] = _ms(t0)

    t1 = time.perf_counter()
    invoices = extract_invoices(result, extractor)
    timings["extract"] = _ms(t1)

    t2 = time.perf_counter()
    tolerance = Decimal(settings.amount_tolerance)
    issues = [
        validate_invoice(
            inv,
            tolerance=tolerance,
            min_confidence=settings.review_confidence_threshold,
            ocr_confidence=pages_ocr_confidence(result.pages, inv.page_start, inv.page_end),
            min_ocr_confidence=settings.ocr_review_confidence,
        )
        for inv in invoices
    ]
    timings["validate"] = _ms(t2)
    timings["total"] = _ms(t0)
    return ProcessedDocument(detected, result, invoices, issues, timings)


def pages_ocr_confidence(pages: Iterable, start: int, end: int) -> float | None:
    """Lowest OCR confidence among an invoice's pages; None if none were OCR'd."""
    values = [
        p.ocr_confidence
        for p in pages
        if start <= p.page_number <= end and p.ocr_confidence is not None
    ]
    return min(values) if values else None


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)
