import uuid
from typing import Annotated

from fastapi import APIRouter, File, Query, Response, UploadFile, status
from sqlalchemy import func, select

from app.api.deps import AppSettings, DbSession, FileStorage
from app.api.serializers import document_detail, documents_out
from app.core.errors import AppError, Conflict
from app.db.models import Document, DocumentStatus, FileKind, JobStatus, Page
from app.schemas.document import (
    DocumentDetail,
    DocumentListOut,
    DocumentOut,
    PageOut,
    StatusOut,
    UploadRejected,
    UploadResponse,
)
from app.services import documents as svc
from app.services.search import escape_like
from app.tasks.process_document import enqueue

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post("", response_model=UploadResponse, status_code=status.HTTP_202_ACCEPTED)
def upload_documents(
    files: Annotated[list[UploadFile], File(description="PDF, image, Excel or CSV files")],
    db: DbSession,
    storage: FileStorage,
    settings: AppSettings,
) -> UploadResponse:
    if len(files) > settings.max_files_per_request:
        raise AppError(f"At most {settings.max_files_per_request} files per request")

    accepted: list[Document] = []
    rejected: list[UploadRejected] = []
    job_ids: list[uuid.UUID] = []
    for upload in files:
        name = upload.filename or "upload"
        try:
            doc = svc.store_upload(db, storage, upload.file, name, settings)
        except AppError as exc:
            # One bad file shouldn't reject the whole batch.
            rejected.append(UploadRejected(filename=name, reason=exc.message))
            continue
        db.flush()
        job_ids.append(svc.create_job(db, doc).id)
        accepted.append(doc)

    db.commit()  # jobs must be visible to workers before they're enqueued
    for job_id in job_ids:
        enqueue(job_id)
    for doc in accepted:
        db.refresh(doc)
    return UploadResponse(accepted=documents_out(db, accepted), rejected=rejected)


@router.get("", response_model=DocumentListOut)
def list_documents(
    db: DbSession,
    status_: Annotated[DocumentStatus | None, Query(alias="status")] = None,
    kind: FileKind | None = None,
    q: Annotated[str | None, Query(description="Filename contains")] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> DocumentListOut:
    stmt = select(Document)
    if status_:
        stmt = stmt.where(Document.status == status_)
    if kind:
        stmt = stmt.where(Document.kind == kind)
    if q:
        stmt = stmt.where(Document.filename.ilike(f"%{escape_like(q)}%", escape="\\"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    docs = db.scalars(stmt.order_by(Document.created_at.desc()).offset(offset).limit(limit)).all()
    return DocumentListOut(items=documents_out(db, docs), total=total)


@router.get("/{document_id}", response_model=DocumentDetail)
def get_document(document_id: uuid.UUID, db: DbSession) -> DocumentDetail:
    return document_detail(db, svc.get_document(db, document_id, full=True))


@router.get("/{document_id}/status", response_model=StatusOut)
def get_status(document_id: uuid.UUID, db: DbSession) -> StatusOut:
    doc = svc.get_document(db, document_id)
    job = svc.latest_jobs(db, [doc.id]).get(doc.id)
    return StatusOut(
        document_id=doc.id,
        status=doc.status,
        stage=job.stage if job else None,
        pages_done=job.pages_done if job else 0,
        pages_total=job.pages_total if job else 0,
        error=doc.error,
    )


@router.get("/{document_id}/pages", response_model=list[PageOut])
def get_pages(
    document_id: uuid.UUID,
    db: DbSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[Page]:
    svc.get_document(db, document_id)
    return list(
        db.scalars(
            select(Page)
            .where(Page.document_id == document_id)
            .order_by(Page.page_number)
            .offset(offset)
            .limit(limit)
        )
    )


@router.get("/{document_id}/file")
def download_file(document_id: uuid.UUID, db: DbSession, storage: FileStorage) -> Response:
    doc = svc.get_document(db, document_id)
    return Response(
        content=storage.get(doc.storage_key),
        media_type=doc.content_type,
        headers={
            "Content-Disposition": f'inline; filename="{doc.filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/{document_id}/reprocess", response_model=DocumentOut, status_code=202)
def reprocess_document(document_id: uuid.UUID, db: DbSession) -> DocumentOut:
    doc = svc.get_document(db, document_id)
    current = svc.latest_jobs(db, [doc.id]).get(doc.id)
    if current and current.status in (JobStatus.QUEUED, JobStatus.RUNNING):
        raise Conflict("Document is already being processed")
    job = svc.create_job(db, doc)
    db.commit()
    enqueue(job.id)
    db.refresh(doc)
    return documents_out(db, [doc])[0]


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: uuid.UUID, db: DbSession, storage: FileStorage) -> Response:
    doc = svc.get_document(db, document_id)
    key = doc.storage_key
    db.delete(doc)
    db.commit()
    storage.delete(key)
    return Response(status_code=204)
