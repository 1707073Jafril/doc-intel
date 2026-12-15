import uuid
from collections import defaultdict
from dataclasses import dataclass

from sqlalchemy import Select, exists, func, select
from sqlalchemy.orm import Session

from app.db.models import Chunk, Document, Invoice, Page
from app.pipeline.embeddings import Embedder
from app.schemas.invoice import InvoiceBrief
from app.schemas.search import SearchFilters, SearchHit, SearchMode

_RRF_K = 60
_CANDIDATES_PER_HIT = 5


@dataclass(slots=True)
class _Candidate:
    document_id: uuid.UUID
    page_number: int | None
    snippet: str | None
    score: float


def search(
    session: Session,
    query: str | None,
    mode: SearchMode,
    filters: SearchFilters,
    embedder: Embedder | None,
    limit: int = 20,
) -> list[SearchHit]:
    doc_ids = _filtered_documents(filters)
    query = (query or "").strip()

    if not query:
        rows = session.execute(doc_ids.order_by(Document.created_at.desc()).limit(limit)).all()
        candidates = [_Candidate(r.id, None, None, 0.0) for r in rows]
    elif mode == "keyword":
        candidates = _keyword(session, query, doc_ids, limit)
    elif mode == "semantic":
        candidates = _semantic(session, query, doc_ids, embedder, limit)
    else:
        candidates = _fuse(
            _keyword(session, query, doc_ids, limit),
            _semantic(session, query, doc_ids, embedder, limit),
            limit,
        )
    return _hydrate(session, candidates)


def _filtered_documents(f: SearchFilters) -> Select:
    stmt = select(Document.id)
    if f.status:
        stmt = stmt.where(Document.status == f.status)
    if not f.touches_invoices:
        return stmt

    inv = select(Invoice.id).where(Invoice.document_id == Document.id)
    if f.supplier:
        inv = inv.where(Invoice.supplier_name.ilike(f"%{escape_like(f.supplier)}%", escape="\\"))
    if f.customer:
        inv = inv.where(Invoice.customer_name.ilike(f"%{escape_like(f.customer)}%", escape="\\"))
    if f.currency:
        inv = inv.where(Invoice.currency == f.currency.upper())
    if f.date_from:
        inv = inv.where(Invoice.invoice_date >= f.date_from)
    if f.date_to:
        inv = inv.where(Invoice.invoice_date <= f.date_to)
    if f.min_total is not None:
        inv = inv.where(Invoice.total >= f.min_total)
    if f.max_total is not None:
        inv = inv.where(Invoice.total <= f.max_total)
    if f.needs_review is not None:
        inv = inv.where(Invoice.needs_review.is_(f.needs_review))
    return stmt.where(exists(inv))


def _keyword(session: Session, query: str, doc_ids: Select, limit: int) -> list[_Candidate]:
    tsq = func.websearch_to_tsquery("english", query)
    rank = func.ts_rank_cd(Page.search_vector, tsq)
    headline = func.ts_headline(
        "english", Page.text, tsq, "MaxFragments=2, MaxWords=18, MinWords=6, StartSel=«, StopSel=»"
    )
    rows = session.execute(
        select(Page.document_id, Page.page_number, rank.label("score"), headline.label("snippet"))
        .where(Page.search_vector.op("@@")(tsq), Page.document_id.in_(doc_ids))
        .order_by(rank.desc())
        .limit(limit * _CANDIDATES_PER_HIT)
    ).all()
    return _best_per_document(
        [_Candidate(r.document_id, r.page_number, r.snippet, float(r.score)) for r in rows], limit
    )


def _semantic(
    session: Session, query: str, doc_ids: Select, embedder: Embedder | None, limit: int
) -> list[_Candidate]:
    if embedder is None:
        return []
    vector = embedder.embed([query])[0]
    distance = Chunk.embedding.cosine_distance(vector)
    rows = session.execute(
        select(Chunk.document_id, Chunk.page_number, Chunk.content, distance.label("distance"))
        .where(Chunk.document_id.in_(doc_ids))
        .order_by(distance)
        .limit(limit * _CANDIDATES_PER_HIT)
    ).all()
    return _best_per_document(
        [
            _Candidate(r.document_id, r.page_number, r.content[:240], 1 - float(r.distance))
            for r in rows
        ],
        limit,
    )


def _fuse(keyword: list[_Candidate], semantic: list[_Candidate], limit: int) -> list[_Candidate]:
    """Reciprocal rank fusion — robust without having to calibrate the two score scales."""
    scores: dict[uuid.UUID, float] = defaultdict(float)
    best: dict[uuid.UUID, _Candidate] = {}
    for results in (keyword, semantic):
        for rank, cand in enumerate(results):
            scores[cand.document_id] += 1 / (_RRF_K + rank + 1)
            best.setdefault(cand.document_id, cand)  # keyword snippet wins: it has highlights
    ordered = sorted(scores, key=scores.__getitem__, reverse=True)[:limit]
    return [
        _Candidate(d, best[d].page_number, best[d].snippet, round(scores[d], 5)) for d in ordered
    ]


def _best_per_document(candidates: list[_Candidate], limit: int) -> list[_Candidate]:
    seen: dict[uuid.UUID, _Candidate] = {}
    for cand in candidates:  # already sorted best-first
        seen.setdefault(cand.document_id, cand)
    return list(seen.values())[:limit]


def _hydrate(session: Session, candidates: list[_Candidate]) -> list[SearchHit]:
    if not candidates:
        return []
    ids = [c.document_id for c in candidates]
    docs = {d.id: d for d in session.scalars(select(Document).where(Document.id.in_(ids)))}
    invoices: dict[uuid.UUID, list[Invoice]] = defaultdict(list)
    for inv in session.scalars(select(Invoice).where(Invoice.document_id.in_(ids))):
        invoices[inv.document_id].append(inv)

    return [
        SearchHit(
            document_id=c.document_id,
            filename=docs[c.document_id].filename,
            status=docs[c.document_id].status,
            page_number=c.page_number,
            snippet=c.snippet,
            score=c.score,
            invoices=[InvoiceBrief.model_validate(i) for i in invoices[c.document_id][:10]],
        )
        for c in candidates
        if c.document_id in docs
    ]


def escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
