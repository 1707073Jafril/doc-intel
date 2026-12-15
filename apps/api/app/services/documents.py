"""Persistence for documents and their processing results. Shared by API routes and tasks."""

import hashlib
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import BinaryIO

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings, get_settings
from app.core.errors import AppError, NotFound
from app.db.models import (
    Chunk,
    Document,
    DocumentStatus,
    Invoice,
    JobStatus,
    LineItem,
    Page,
    ProcessingJob,
    Severity,
    ValidationIssue,
)
from app.pipeline.detect import detect_file
from app.pipeline.embeddings import Embedder, chunk_text
from app.pipeline.normalize import invoice_number_key, supplier_key
from app.pipeline.types import DetectedFile, PageText
from app.pipeline.validation.duplicates import duplicate_issues, find_duplicates
from app.pipeline.validation.rules import Issue, needs_review, validate_invoice
from app.schemas.extraction import ExtractedInvoice
from app.services.storage import Storage

_READ_CHUNK = 1 << 20


class FileTooLarge(AppError):
    status_code = 413
    code = "file_too_large"


def store_upload(
    session: Session, storage: Storage, stream: BinaryIO, filename: str, settings: Settings
) -> Document:
    """Hash and size-check the stream, sniff its type, then store it. Never loads the whole file."""
    filename = _safe_filename(filename)
    head = stream.read(8192)
    detected: DetectedFile = detect_file(head, filename)

    digest = hashlib.sha256(head)
    size = len(head)
    while chunk := stream.read(_READ_CHUNK):
        size += len(chunk)
        if size > settings.max_upload_bytes:
            raise FileTooLarge(f"{filename} exceeds {settings.max_upload_mb} MB")
        digest.update(chunk)
    sha = digest.hexdigest()

    doc_id = uuid.uuid4()
    key = f"{sha[:2]}/{doc_id}/{filename}"
    stream.seek(0)
    storage.put(key, stream)

    existing = session.scalar(
        select(Document.id).where(Document.sha256 == sha).order_by(Document.created_at).limit(1)
    )
    doc = Document(
        id=doc_id,
        filename=filename,
        content_type=detected.content_type,
        kind=detected.kind,
        size_bytes=size,
        sha256=sha,
        storage_key=key,
        duplicate_of_id=existing,
    )
    session.add(doc)
    return doc


def get_document(session: Session, document_id: uuid.UUID, *, full: bool = False) -> Document:
    stmt = select(Document).where(Document.id == document_id)
    if full:
        stmt = stmt.options(
            selectinload(Document.invoices).selectinload(Invoice.line_items),
            selectinload(Document.invoices).selectinload(Invoice.issues),
            selectinload(Document.invoices).selectinload(Invoice.corrections),
            selectinload(Document.issues),
            selectinload(Document.jobs),
        )
    doc = session.scalar(stmt)
    if doc is None:
        raise NotFound(f"Document {document_id} not found")
    return doc


def latest_jobs(
    session: Session, document_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, ProcessingJob]:
    if not document_ids:
        return {}
    newest = (
        select(ProcessingJob.document_id, func.max(ProcessingJob.attempt).label("attempt"))
        .where(ProcessingJob.document_id.in_(document_ids))
        .group_by(ProcessingJob.document_id)
        .subquery()
    )
    jobs = session.scalars(
        select(ProcessingJob).join(
            newest,
            (ProcessingJob.document_id == newest.c.document_id)
            & (ProcessingJob.attempt == newest.c.attempt),
        )
    )
    return {job.document_id: job for job in jobs}


def counts_by_document(
    session: Session, document_ids: Sequence[uuid.UUID]
) -> tuple[dict[uuid.UUID, int], dict[uuid.UUID, int]]:
    if not document_ids:
        return {}, {}
    invoices = dict(
        session.execute(
            select(Invoice.document_id, func.count())
            .where(Invoice.document_id.in_(document_ids))
            .group_by(Invoice.document_id)
        ).all()
    )
    issues = dict(
        session.execute(
            select(ValidationIssue.document_id, func.count())
            .where(
                ValidationIssue.document_id.in_(document_ids),
                ValidationIssue.severity == Severity.ERROR,
            )
            .group_by(ValidationIssue.document_id)
        ).all()
    )
    return invoices, issues


def create_job(session: Session, doc: Document) -> ProcessingJob:
    attempt = (
        session.scalar(
            select(func.max(ProcessingJob.attempt)).where(ProcessingJob.document_id == doc.id)
        )
        or 0
    )
    job = ProcessingJob(document_id=doc.id, attempt=attempt + 1)
    doc.status = DocumentStatus.QUEUED
    doc.error = None
    session.add(job)
    session.flush()
    return job


def clear_results(session: Session, document_id: uuid.UUID) -> None:
    for model in (Chunk, ValidationIssue, Invoice, Page):
        session.execute(delete(model).where(model.document_id == document_id))


def mark_started(session: Session, job: ProcessingJob, doc: Document) -> None:
    job.status = JobStatus.RUNNING
    job.stage = "ingest"
    job.started_at = datetime.now(UTC)
    job.error = None
    doc.status = DocumentStatus.PROCESSING


def mark_failed(session: Session, job: ProcessingJob, doc: Document, error: str) -> None:
    job.status = JobStatus.FAILED
    job.error = error[:2000]
    job.finished_at = datetime.now(UTC)
    doc.status = DocumentStatus.FAILED
    doc.error = error[:2000]


def record_timing(job: ProcessingJob, stage: str, ms: int) -> None:
    job.timings_ms = {**(job.timings_ms or {}), stage: ms}  # reassign so SQLAlchemy sees the change


def save_pages(
    session: Session, job_id: uuid.UUID, document_id: uuid.UUID, pages: list[PageText]
) -> None:
    numbers = [p.page_number for p in pages]
    # Idempotent: a retried batch replaces its own pages.
    session.execute(
        delete(Page).where(Page.document_id == document_id, Page.page_number.in_(numbers))
    )
    session.add_all(
        Page(
            document_id=document_id,
            page_number=p.page_number,
            text=p.text.replace("\x00", ""),
            method=p.method,
            ocr_confidence=p.ocr_confidence,
        )
        for p in pages
    )
    session.execute(
        update(ProcessingJob)
        .where(ProcessingJob.id == job_id)
        .values(pages_done=ProcessingJob.pages_done + len(pages))
    )


def save_invoices(
    session: Session, doc: Document, extracted: list[ExtractedInvoice]
) -> list[Invoice]:
    invoices = []
    for item in extracted:
        inv = Invoice(
            document_id=doc.id,
            page_start=item.page_start,
            page_end=item.page_end,
            invoice_number=item.invoice_number,
            invoice_date=item.invoice_date,
            supplier_name=item.supplier_name,
            customer_name=item.customer_name,
            subtotal=_money(item.subtotal),
            tax=_money(item.tax),
            total=_money(item.total),
            currency=item.currency,
            confidence=item.confidence,
            evidence=item.evidence,
            extraction_method=item.method,
            raw=item.model_dump(mode="json", exclude={"evidence", "confidence"}),
            line_items=[
                LineItem(
                    position=i,
                    description=li.description,
                    quantity=li.quantity,
                    unit_price=li.unit_price,
                    amount=_money(li.amount),
                )
                for i, li in enumerate(item.line_items, start=1)
            ],
        )
        refresh_keys(inv)
        session.add(inv)
        invoices.append(inv)
    session.flush()
    return invoices


def refresh_keys(inv: Invoice) -> None:
    inv.invoice_number_key = invoice_number_key(inv.invoice_number)
    inv.supplier_key = supplier_key(inv.supplier_name)


def revalidate(session: Session, inv: Invoice, settings: Settings | None = None) -> list[Issue]:
    settings = settings or get_settings()
    session.execute(delete(ValidationIssue).where(ValidationIssue.invoice_id == inv.id))
    page_conf = session.scalars(
        select(Page.ocr_confidence).where(
            Page.document_id == inv.document_id,
            Page.page_number.between(inv.page_start, inv.page_end),
            Page.ocr_confidence.is_not(None),
        )
    ).all()
    issues = validate_invoice(
        inv,
        tolerance=Decimal(settings.amount_tolerance),
        min_confidence=settings.review_confidence_threshold,
        ocr_confidence=min(page_conf) if page_conf else None,
        min_ocr_confidence=settings.ocr_review_confidence,
    )
    issues += duplicate_issues(inv, find_duplicates(session, inv))
    session.add_all(
        ValidationIssue(
            document_id=inv.document_id,
            invoice_id=inv.id,
            code=i.code,
            severity=i.severity,
            field=i.field,
            message=i.message,
        )
        for i in issues
    )
    inv.needs_review = needs_review(issues) and not inv.reviewed
    return issues


def add_document_issue(session: Session, doc: Document, code: str, message: str) -> None:
    session.add(
        ValidationIssue(document_id=doc.id, code=code, severity=Severity.ERROR, message=message)
    )


def index_document(session: Session, doc: Document, embedder: Embedder) -> int:
    pages = session.scalars(
        select(Page).where(Page.document_id == doc.id).order_by(Page.page_number)
    )
    pieces = [(p.page_number, chunk) for p in pages for chunk in chunk_text(p.text)]
    if not pieces:
        return 0
    vectors = embedder.embed([text for _, text in pieces])
    session.add_all(
        Chunk(document_id=doc.id, page_number=num, content=text, embedding=vec)
        for (num, text), vec in zip(pieces, vectors, strict=True)
    )
    return len(pieces)


def refresh_document_status(session: Session, doc: Document) -> None:
    flagged = session.scalar(
        select(func.count()).where(Invoice.document_id == doc.id, Invoice.needs_review.is_(True))
    )
    doc_level = session.scalar(
        select(func.count()).where(
            ValidationIssue.document_id == doc.id,
            ValidationIssue.invoice_id.is_(None),
            ValidationIssue.severity == Severity.ERROR,
        )
    )
    doc.status = DocumentStatus.NEEDS_REVIEW if (flagged or doc_level) else DocumentStatus.COMPLETED


def _money(value: Decimal | None) -> Decimal | None:
    return value.quantize(Decimal("0.01")) if value is not None else None


def _safe_filename(name: str) -> str:
    base = name.replace("\\", "/").rsplit("/", 1)[-1].strip() or "upload"
    cleaned = "".join(c for c in base if c.isalnum() or c in " ._-()")
    return cleaned[:200] or "upload"
