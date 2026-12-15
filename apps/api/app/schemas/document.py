import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.db.models.enums import DocumentStatus, FileKind, JobStatus, PageMethod
from app.schemas.invoice import InvoiceOut, IssueOut


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID
    attempt: int
    status: JobStatus
    stage: str
    pages_total: int
    pages_done: int
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    duration_ms: int | None
    timings_ms: dict[str, int]

    @property
    def progress(self) -> float:
        return self.pages_done / self.pages_total if self.pages_total else 0.0


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    filename: str
    content_type: str
    kind: FileKind
    size_bytes: int
    sha256: str
    status: DocumentStatus
    page_count: int | None
    error: str | None
    duplicate_of_id: uuid.UUID | None
    created_at: datetime
    processed_at: datetime | None
    invoice_count: int = 0
    issue_count: int = 0
    latest_job: JobOut | None = None


class DocumentDetail(DocumentOut):
    invoices: list[InvoiceOut]
    document_issues: list[IssueOut]
    jobs: list[JobOut]


class DocumentListOut(BaseModel):
    items: list[DocumentOut]
    total: int


class UploadRejected(BaseModel):
    filename: str
    reason: str


class UploadResponse(BaseModel):
    accepted: list[DocumentOut]
    rejected: list[UploadRejected]


class PageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    page_number: int
    text: str
    method: PageMethod
    ocr_confidence: float | None


class StatusOut(BaseModel):
    document_id: uuid.UUID
    status: DocumentStatus
    stage: str | None
    pages_done: int
    pages_total: int
    error: str | None


class StatsOut(BaseModel):
    documents: dict[str, int]
    invoices: int
    needs_review: int
    open_errors: int
    avg_processing_ms: int | None
