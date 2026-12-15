"""Background processing.

    process_document ──┬─ ocr_pages(batch 1) ─┐
                       ├─ ocr_pages(batch 2) ─┼─► finalize_document
                       └─ ocr_pages(batch n) ─┘

Small files skip the fan-out and run inline. Spreadsheets and images go straight to finalize.
"""

import logging
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

from celery import chord

from app.core.config import get_settings
from app.core.errors import AppError
from app.db.models import Document, FileKind, JobStatus, Page, ProcessingJob
from app.db.session import session_scope
from app.pipeline import orchestrator
from app.pipeline.embeddings import get_embedder
from app.pipeline.extraction.extractor import get_extractor
from app.pipeline.extraction.llm_client import LlmError
from app.pipeline.ingest.pdf import attach_tables, count_pages
from app.pipeline.types import IngestResult, PageText
from app.services import documents as svc
from app.services.storage import get_storage
from app.worker import celery_app

log = logging.getLogger(__name__)

LLM_MAX_RETRIES = 3


class JobFailed(Exception):
    pass


@contextmanager
def _failing_job(job_id: str) -> Iterator[None]:
    """Record any unexpected error on the job and document before re-raising."""
    try:
        yield
    except LlmError:
        raise  # handled by the task's retry logic
    except Exception as exc:
        message = exc.message if isinstance(exc, AppError) else f"{type(exc).__name__}: {exc}"
        log.exception("job failed", extra={"job_id": job_id})
        with session_scope() as session:
            job = session.get(ProcessingJob, uuid.UUID(job_id))
            if job and job.status != JobStatus.FAILED:
                svc.mark_failed(session, job, job.document, message)
        raise JobFailed(message) from exc


def enqueue(job_id: uuid.UUID) -> None:
    process_document.delay(str(job_id))


@celery_app.task(name="documents.process")
def process_document(job_id: str) -> None:
    settings = get_settings()
    with _failing_job(job_id):
        with session_scope() as session:
            job = session.get(ProcessingJob, uuid.UUID(job_id))
            if job is None:
                log.warning("job vanished before it started", extra={"job_id": job_id})
                return
            doc = job.document
            svc.clear_results(session, doc.id)
            svc.mark_started(session, job, doc)
            storage_key, filename, kind = doc.storage_key, doc.filename, doc.kind

        data = get_storage().get(storage_key)
        detected = orchestrator.detect(data, filename)

        if kind != FileKind.PDF:
            result = orchestrator.ingest(data, detected, settings=settings)
            _store_pages(job_id, result.pages, total=len(result.pages))
            finalize_document(None, job_id)
            return

        total = count_pages(data)
        batches = [
            list(range(start, min(start + settings.page_batch_size, total + 1)))
            for start in range(1, total + 1, settings.page_batch_size)
        ]
        with session_scope() as session:
            job = session.get(ProcessingJob, uuid.UUID(job_id))
            job.pages_total = total
            job.document.page_count = total

        if len(batches) == 1:
            ocr_pages(job_id, batches[0])
            finalize_document(None, job_id)
        else:
            chord(ocr_pages.s(job_id, b) for b in batches)(finalize_document.s(job_id))


@celery_app.task(name="documents.ocr_pages", autoretry_for=(OSError,), max_retries=2)
def ocr_pages(job_id: str, page_numbers: list[int]) -> int:
    with _failing_job(job_id):
        with session_scope() as session:
            job = session.get(ProcessingJob, uuid.UUID(job_id))
            if job is None or job.status == JobStatus.FAILED:
                return 0  # a sibling batch already failed the job
            storage_key = job.document.storage_key

        data = get_storage().get(storage_key)
        detected = orchestrator.detect(data, "document.pdf")
        result = orchestrator.ingest(data, detected, page_numbers=page_numbers)
        _store_pages(job_id, result.pages)
        return len(result.pages)


@celery_app.task(name="documents.finalize", bind=True, max_retries=LLM_MAX_RETRIES)
def finalize_document(self, _batch_results: object, job_id: str) -> None:
    settings = get_settings()
    try:
        with _failing_job(job_id):
            _finalize(job_id, settings)
    except LlmError as exc:
        retries = self.request.retries or 0
        if retries < LLM_MAX_RETRIES and not settings.celery_eager:
            raise self.retry(exc=exc, countdown=15 * 2**retries) from exc
        with _failing_job(job_id):
            raise RuntimeError(f"LLM extraction failed after retries: {exc}") from exc


def _finalize(job_id: str, settings) -> None:
    with session_scope() as session:
        job = session.get(ProcessingJob, uuid.UUID(job_id))
        if job is None or job.status == JobStatus.FAILED:
            return
        doc: Document = job.document
        if job.started_at:
            svc.record_timing(job, "ingest", _ms_since(job.started_at))
        job.stage = "extract"
        pages = [
            PageText(p.page_number, p.text, p.method, p.ocr_confidence)
            for p in session.query(Page).filter_by(document_id=doc.id).order_by(Page.page_number)
        ]
        kind, storage_key, filename = doc.kind, doc.storage_key, doc.filename

    # Spreadsheets are re-parsed for column-aware extraction; it's cheap compared to OCR.
    result = IngestResult(pages, page_count=len(pages))
    if kind == FileKind.SPREADSHEET:
        data = get_storage().get(storage_key)
        result = orchestrator.ingest(data, orchestrator.detect(data, filename))
    elif kind == FileKind.PDF:
        try:  # ruled tables are not stored with the pages; re-read them from the original
            attach_tables(get_storage().get(storage_key), pages)
        except Exception:
            log.warning("table extraction skipped for %s", filename, exc_info=True)

    t0 = time.perf_counter()
    extracted = orchestrator.extract_invoices(result, get_extractor())
    extract_ms = _ms(t0)

    with session_scope() as session:
        job = session.get(ProcessingJob, uuid.UUID(job_id))
        doc = job.document
        svc.record_timing(job, "extract", extract_ms)

        job.stage = "validate"
        t0 = time.perf_counter()
        invoices = svc.save_invoices(session, doc, extracted)
        for inv in invoices:
            svc.revalidate(session, inv, settings)
        if not invoices:
            svc.add_document_issue(
                session, doc, "no_invoice_found", "No invoice data could be extracted"
            )
        svc.record_timing(job, "validate", _ms(t0))

        job.stage = "index"
        t0 = time.perf_counter()
        try:
            with session.begin_nested():
                svc.index_document(session, doc, get_embedder())
        except Exception:
            # Semantic search is a nice-to-have; keyword search still works without chunks.
            log.exception("indexing failed", extra={"document_id": str(doc.id)})
        svc.record_timing(job, "index", _ms(t0))

        svc.refresh_document_status(session, doc)
        job.stage = "done"
        job.status = JobStatus.SUCCEEDED
        job.finished_at = datetime.now(UTC)
        doc.processed_at = job.finished_at
        log.info(
            "document processed",
            extra={"document_id": str(doc.id), "job_id": job_id, "duration_ms": job.duration_ms},
        )


def _store_pages(job_id: str, pages: list[PageText], total: int | None = None) -> None:
    with session_scope() as session:
        job = session.get(ProcessingJob, uuid.UUID(job_id))
        if total is not None:
            job.pages_total = total
            job.document.page_count = total
        svc.save_pages(session, job.id, job.document_id, pages)


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


def _ms_since(moment: datetime) -> int:
    return int((datetime.now(UTC) - moment).total_seconds() * 1000)
