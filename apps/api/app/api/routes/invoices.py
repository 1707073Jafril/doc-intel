import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.api.deps import ApiKey, AppSettings, DbSession
from app.core.errors import NotFound
from app.db.models import Correction, Invoice, LineItem
from app.schemas.invoice import InvoiceBrief, InvoiceCorrection, InvoiceListOut, InvoiceOut
from app.services import documents as svc
from app.services.search import escape_like

router = APIRouter(prefix="/invoices", tags=["invoices"])

_SCALARS = (
    "invoice_number", "invoice_date", "supplier_name", "customer_name",
    "subtotal", "tax", "total", "currency",
)  # fmt: skip


@router.get("", response_model=InvoiceListOut)
def list_invoices(
    db: DbSession,
    needs_review: bool | None = None,
    supplier: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> InvoiceListOut:
    stmt = select(Invoice)
    if needs_review is not None:
        stmt = stmt.where(Invoice.needs_review.is_(needs_review))
    if supplier:
        stmt = stmt.where(Invoice.supplier_name.ilike(f"%{escape_like(supplier)}%", escape="\\"))
    if date_from:
        stmt = stmt.where(Invoice.invoice_date >= date_from)
    if date_to:
        stmt = stmt.where(Invoice.invoice_date <= date_to)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Invoice.created_at.desc()).offset(offset).limit(limit))
    return InvoiceListOut(items=[InvoiceBrief.model_validate(r) for r in rows], total=total)


@router.get("/{invoice_id}", response_model=InvoiceOut)
def get_invoice(invoice_id: uuid.UUID, db: DbSession) -> Invoice:
    return _load(db, invoice_id)


@router.patch("/{invoice_id}", response_model=InvoiceOut)
def correct_invoice(
    invoice_id: uuid.UUID,
    body: InvoiceCorrection,
    db: DbSession,
    settings: AppSettings,
    api_key: ApiKey,
) -> Invoice:
    inv = _load(db, invoice_id)
    changes = body.model_dump(exclude_unset=True)
    author = f"api-key:{api_key[:4]}…"

    confidence = dict(inv.confidence)
    for field in _SCALARS:
        if field not in changes:
            continue
        old, new = getattr(inv, field), changes[field]
        if old == new:
            continue
        db.add(
            Correction(
                invoice_id=inv.id,
                field=field,
                old_value=_s(old),
                new_value=_s(new),
                corrected_by=author,
            )
        )
        setattr(inv, field, new)
        confidence[field] = 1.0  # a human confirmed it
    inv.confidence = confidence

    if body.line_items is not None:
        db.add(
            Correction(
                invoice_id=inv.id,
                field="line_items",
                old_value=f"{len(inv.line_items)} items",
                new_value=f"{len(body.line_items)} items",
                corrected_by=author,
            )
        )
        inv.line_items = [
            LineItem(position=i, **item.model_dump()) for i, item in enumerate(body.line_items, 1)
        ]

    svc.refresh_keys(inv)
    db.flush()
    svc.revalidate(db, inv, settings)
    svc.refresh_document_status(db, inv.document)
    db.commit()
    return _load(db, invoice_id)


@router.post("/{invoice_id}/approve", response_model=InvoiceOut)
def approve_invoice(invoice_id: uuid.UUID, db: DbSession) -> Invoice:
    """Reviewer accepts the record as-is, clearing it from the review queue."""
    inv = _load(db, invoice_id)
    inv.reviewed = True
    inv.needs_review = False
    db.flush()
    svc.refresh_document_status(db, inv.document)
    db.commit()
    return _load(db, invoice_id)


def _load(db: DbSession, invoice_id: uuid.UUID) -> Invoice:
    db.expire_all()
    inv = db.scalar(
        select(Invoice)
        .where(Invoice.id == invoice_id)
        .options(
            selectinload(Invoice.line_items),
            selectinload(Invoice.issues),
            selectinload(Invoice.corrections),
        )
    )
    if inv is None:
        raise NotFound(f"Invoice {invoice_id} not found")
    return inv


def _s(value: object) -> str | None:
    return None if value is None else str(value)
