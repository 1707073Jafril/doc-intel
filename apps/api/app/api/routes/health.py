from fastapi import APIRouter
from sqlalchemy import case, func, select, text

from app.api.deps import DbSession
from app.db.models import Document, Invoice, JobStatus, ProcessingJob, Severity, ValidationIssue
from app.schemas.document import StatsOut

router = APIRouter()
stats_router = APIRouter(tags=["stats"])


@router.get("/health", tags=["health"])
def health(db: DbSession) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@stats_router.get("/stats", response_model=StatsOut)
def stats(db: DbSession) -> StatsOut:
    by_status = dict(
        db.execute(select(Document.status, func.count()).group_by(Document.status)).all()
    )
    invoices, flagged = db.execute(
        select(func.count(), func.count(case((Invoice.needs_review.is_(True), 1))))
    ).one()
    open_errors = db.scalar(
        select(func.count())
        .select_from(ValidationIssue)
        .join(Invoice, ValidationIssue.invoice_id == Invoice.id)
        .where(ValidationIssue.severity == Severity.ERROR, Invoice.needs_review.is_(True))
    )
    avg_ms = db.scalar(
        select(
            func.avg(
                func.extract("epoch", ProcessingJob.finished_at - ProcessingJob.started_at) * 1000
            )
        ).where(ProcessingJob.status == JobStatus.SUCCEEDED)
    )
    return StatsOut(
        documents={str(k): v for k, v in by_status.items()},
        invoices=invoices,
        needs_review=flagged,
        open_errors=open_errors or 0,
        avg_processing_ms=int(avg_ms) if avg_ms is not None else None,
    )
