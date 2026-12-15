import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.models.enums import Severity
from app.pipeline.normalize import parse_currency


class LineItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    position: int
    description: str | None
    quantity: Decimal | None
    unit_price: Decimal | None
    amount: Decimal | None


class IssueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    invoice_id: uuid.UUID | None
    code: str
    severity: Severity
    field: str | None
    message: str


class CorrectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    field: str
    old_value: str | None
    new_value: str | None
    corrected_by: str
    created_at: datetime


class InvoiceBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID
    invoice_number: str | None
    invoice_date: date | None
    supplier_name: str | None
    customer_name: str | None
    total: Decimal | None
    currency: str | None
    needs_review: bool
    reviewed: bool


class InvoiceOut(InvoiceBrief):
    page_start: int
    page_end: int
    subtotal: Decimal | None
    tax: Decimal | None
    confidence: dict[str, float]
    evidence: dict[str, str]
    extraction_method: str
    line_items: list[LineItemOut]
    issues: list[IssueOut]
    corrections: list[CorrectionOut]
    updated_at: datetime


class LineItemIn(BaseModel):
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None


class InvoiceCorrection(BaseModel):
    """Only the fields present in the request are changed; send null to clear a value."""

    model_config = ConfigDict(extra="forbid")

    invoice_number: str | None = Field(default=None, max_length=128)
    invoice_date: date | None = None
    supplier_name: str | None = Field(default=None, max_length=256)
    customer_name: str | None = Field(default=None, max_length=256)
    subtotal: Decimal | None = Field(default=None, max_digits=14, decimal_places=2)
    tax: Decimal | None = Field(default=None, max_digits=14, decimal_places=2)
    total: Decimal | None = Field(default=None, max_digits=14, decimal_places=2)
    currency: str | None = None
    line_items: list[LineItemIn] | None = None

    @field_validator("currency")
    @classmethod
    def _currency(cls, v: str | None) -> str | None:
        if v is None:
            return None
        code = parse_currency(v)
        if code is None:
            raise ValueError("currency must be an ISO 4217 code")
        return code


class InvoiceListOut(BaseModel):
    items: list[InvoiceBrief]
    total: int
