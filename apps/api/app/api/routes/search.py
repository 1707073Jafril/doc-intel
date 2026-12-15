from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import AppSettings, DbSession
from app.core.errors import AppError
from app.db.models import Invoice
from app.pipeline.embeddings import Embedder, HashingEmbedder, get_embedder
from app.pipeline.validation.reconcile import reconcile
from app.schemas.search import (
    FieldDiffOut,
    MatchOut,
    ReconcileRequest,
    ReconcileResponse,
    SearchFilters,
    SearchMode,
    SearchResponse,
)
from app.services.search import search

router = APIRouter(tags=["search"])


def _embedder(settings: AppSettings) -> Embedder:
    return (
        get_embedder() if settings.embeddings_enabled else HashingEmbedder(settings.embedding_dim)
    )


@router.get("/search", response_model=SearchResponse)
def search_documents(
    db: DbSession,
    filters: Annotated[SearchFilters, Depends()],
    embedder: Annotated[Embedder, Depends(_embedder)],
    q: Annotated[str | None, Query(max_length=500)] = None,
    mode: SearchMode = "hybrid",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> SearchResponse:
    hits = search(db, q, mode, filters, embedder, limit)
    return SearchResponse(query=q, mode=mode, hits=hits)


@router.post("/reconcile", response_model=ReconcileResponse)
def reconcile_documents(body: ReconcileRequest, db: DbSession) -> ReconcileResponse:
    left = _invoices(db, body.left_document_ids)
    right = _invoices(db, body.right_document_ids)
    if not left or not right:
        raise AppError("Both sides need at least one processed invoice")

    report = reconcile(left, right)
    return ReconcileResponse(
        summary=report.summary,
        matches=[
            MatchOut(
                invoice_number=m.invoice_number,
                left_invoice_id=m.left_id,
                right_invoice_id=m.right_id,
                consistent=m.consistent,
                differences=[
                    FieldDiffOut(field=d.field, left=d.left, right=d.right) for d in m.differences
                ],
            )
            for m in report.matches
        ],
        only_left=report.only_left,
        only_right=report.only_right,
    )


def _invoices(db: Session, document_ids) -> list[Invoice]:
    return list(db.scalars(select(Invoice).where(Invoice.document_id.in_(document_ids))))
