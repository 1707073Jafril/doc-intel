import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.db.models.enums import DocumentStatus
from app.schemas.invoice import InvoiceBrief

SearchMode = Literal["keyword", "semantic", "hybrid"]


class SearchFilters(BaseModel):
    status: DocumentStatus | None = None
    supplier: str | None = None
    customer: str | None = None
    currency: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    min_total: Decimal | None = None
    max_total: Decimal | None = None
    needs_review: bool | None = None

    @property
    def touches_invoices(self) -> bool:
        return any(v is not None for k, v in self.model_dump().items() if k != "status")


class SearchHit(BaseModel):
    document_id: uuid.UUID
    filename: str
    status: DocumentStatus
    page_number: int | None
    snippet: str | None
    score: float
    invoices: list[InvoiceBrief] = Field(default_factory=list)


class SearchResponse(BaseModel):
    query: str | None
    mode: SearchMode
    hits: list[SearchHit]


class ReconcileRequest(BaseModel):
    left_document_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    right_document_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


class FieldDiffOut(BaseModel):
    field: str
    left: str | None
    right: str | None


class MatchOut(BaseModel):
    invoice_number: str
    left_invoice_id: uuid.UUID
    right_invoice_id: uuid.UUID
    consistent: bool
    differences: list[FieldDiffOut]


class ReconcileResponse(BaseModel):
    summary: dict[str, int]
    matches: list[MatchOut]
    only_left: list[uuid.UUID]
    only_right: list[uuid.UUID]
