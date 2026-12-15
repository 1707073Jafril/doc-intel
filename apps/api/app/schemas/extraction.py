from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

from app.pipeline.normalize import parse_amount, parse_currency, parse_date

SCALAR_FIELDS = (
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "customer_name",
    "subtotal",
    "tax",
    "total",
    "currency",
)
REQUIRED_FIELDS = ("invoice_number", "invoice_date", "supplier_name", "total", "currency")


class ExtractedLineItem(BaseModel):
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None

    @field_validator("quantity", "unit_price", "amount", mode="before")
    @classmethod
    def _amount(cls, v: object) -> Decimal | None:
        return parse_amount(v)


class ExtractedInvoice(BaseModel):
    """Output of any extractor. Missing values stay None — extractors must never guess."""

    invoice_number: str | None = None
    invoice_date: date | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    currency: str | None = None
    line_items: list[ExtractedLineItem] = Field(default_factory=list)

    confidence: dict[str, float] = Field(default_factory=dict)
    evidence: dict[str, str] = Field(default_factory=dict)
    method: str = "unknown"
    page_start: int = 1
    page_end: int = 1

    @field_validator("subtotal", "tax", "total", mode="before")
    @classmethod
    def _amount(cls, v: object) -> Decimal | None:
        return parse_amount(v)

    @field_validator("invoice_date", mode="before")
    @classmethod
    def _date(cls, v: object) -> date | None:
        return parse_date(v)

    @field_validator("currency", mode="before")
    @classmethod
    def _currency(cls, v: object) -> str | None:
        return parse_currency(v)

    @field_validator("invoice_number", "supplier_name", "customer_name", mode="before")
    @classmethod
    def _text(cls, v: object) -> str | None:
        if v is None:
            return None
        text = " ".join(str(v).split())
        return text or None

    def missing_fields(self) -> list[str]:
        return [f for f in REQUIRED_FIELDS if getattr(self, f) is None]
