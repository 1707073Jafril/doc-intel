from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.api.deps import DbSession
from app.db.models import Document, DocumentStatus, JobStatus, ProcessingJob
from app.schemas.document import JobOut
from app.services import documents as svc
from app.tasks.process_document import enqueue

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("", response_model=list[JobOut])
def list_jobs(
    db: DbSession,
    status: JobStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ProcessingJob]:
    stmt = select(ProcessingJob).order_by(ProcessingJob.created_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(ProcessingJob.status == status)
    return list(db.scalars(stmt))


@router.post("/reprocess-failed", status_code=202)
def reprocess_failed(
    db: DbSession, limit: Annotated[int, Query(ge=1, le=500)] = 100
) -> dict[str, int]:
    docs = db.scalars(
        select(Document)
        .where(Document.status == DocumentStatus.FAILED)
        .order_by(Document.updated_at)
        .limit(limit)
    ).all()
    job_ids = [svc.create_job(db, doc).id for doc in docs]
    db.commit()
    for job_id in job_ids:
        enqueue(job_id)
    remaining = db.scalar(select(func.count()).where(Document.status == DocumentStatus.FAILED))
    return {"requeued": len(job_ids), "still_failed": remaining or 0}
