"""Deterministic validation. Works on both ExtractedInvoice and the Invoice ORM model."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Protocol

from app.db.models.enums import Severity
from app.schemas.extraction import REQUIRED_FIELDS

_CRITICAL = {"invoice_number", "total"}
_MAX_REASONABLE_TAX_RATE = Decimal("0.5")
_REVIEW_CODES = {"low_confidence", "ambiguous_date", "low_ocr_confidence", "suspect_party_name"}
# Street / unit / state+ZIP fragments: a company name should not contain them.
_ADDRESS_LIKE = re.compile(
    r"^\d{1,6}\s+[A-Za-z]|\b(?:suite|apt\.?|unit|ste\.?|p\.?o\.? box)\s*#?\d|\b[A-Z]{2},?\s+\d{5}(?:-\d{4})?\b",
    re.I,
)
# Numeric day/month/year with a 4- or 2-digit year; not preceded by a digit, so ISO dates are skipped.
_NUMERIC_DATE = re.compile(r"(?<!\d)(\d{1,2})([/.\-])(\d{1,2})\2(?:\d{4}|\d{2})(?!\d)")


class LineLike(Protocol):
    description: str | None
    quantity: Decimal | None
    unit_price: Decimal | None
    amount: Decimal | None


class InvoiceLike(Protocol):
    invoice_number: str | None
    invoice_date: date | None
    supplier_name: str | None
    subtotal: Decimal | None
    tax: Decimal | None
    total: Decimal | None
    currency: str | None
    confidence: dict[str, float]

    @property
    def line_items(self) -> Sequence[LineLike]: ...


@dataclass(frozen=True, slots=True)
class Issue:
    code: str
    severity: Severity
    message: str
    field: str | None = None


def validate_invoice(
    inv: InvoiceLike,
    *,
    tolerance: Decimal = Decimal("0.02"),
    min_confidence: float = 0.6,
    today: date | None = None,
    ocr_confidence: float | None = None,
    min_ocr_confidence: float = 0.0,
) -> list[Issue]:
    issues: list[Issue] = []
    issues += _missing_fields(inv)
    issues += _negative_amounts(inv)
    issues += _line_item_math(inv, tolerance)
    issues += _totals(inv, tolerance)
    issues += _dates(inv, today or date.today())
    issues += _low_confidence(inv, min_confidence)
    issues += _ocr_quality(ocr_confidence, min_ocr_confidence)
    issues += _party_names(inv)
    return issues


def needs_review(issues: Sequence[Issue]) -> bool:
    return any(
        i.severity == Severity.ERROR
        or i.code in _REVIEW_CODES
        or (i.code == "missing_field" and i.field == "currency")
        for i in issues
    )


def _missing_fields(inv: InvoiceLike) -> list[Issue]:
    return [
        Issue(
            "missing_field",
            Severity.ERROR if name in _CRITICAL else Severity.WARNING,
            f"{name.replace('_', ' ').capitalize()} is missing",
            name,
        )
        for name in REQUIRED_FIELDS
        if getattr(inv, name) is None
    ]


def _negative_amounts(inv: InvoiceLike) -> list[Issue]:
    return [
        Issue("negative_amount", Severity.WARNING, f"{name} is negative (credit note?)", name)
        for name in ("subtotal", "tax", "total")
        if (value := getattr(inv, name)) is not None and value < 0
    ]


def _line_item_math(inv: InvoiceLike, tolerance: Decimal) -> list[Issue]:
    issues = []
    for pos, item in enumerate(inv.line_items, start=1):
        if None in (item.quantity, item.unit_price, item.amount):
            continue
        expected = (item.quantity * item.unit_price).quantize(Decimal("0.01"))
        if abs(expected - item.amount) > tolerance:
            issues.append(
                Issue(
                    "line_item_math",
                    Severity.ERROR,
                    f"Line {pos}: {item.quantity} × {item.unit_price} = {expected}, "
                    f"but amount is {item.amount}",
                    "line_items",
                )
            )
    return issues


def _totals(inv: InvoiceLike, tolerance: Decimal) -> list[Issue]:
    issues = []
    amounts = [i.amount for i in inv.line_items if i.amount is not None]
    # Rounding drifts by up to a cent per line.
    lines_tolerance = tolerance + Decimal("0.01") * len(amounts)

    if amounts and len(amounts) == len(inv.line_items):
        line_sum = sum(amounts, Decimal(0))
        target, label = (inv.subtotal, "subtotal") if inv.subtotal is not None else (None, None)
        if target is None and inv.tax is None and inv.total is not None:
            target, label = inv.total, "total"
        if target is not None and abs(line_sum - target) > lines_tolerance:
            issues.append(
                Issue(
                    "line_items_sum_mismatch",
                    Severity.ERROR,
                    f"Line items add up to {line_sum}, but {label} is {target}",
                    label,
                )
            )

    if None not in (inv.subtotal, inv.tax, inv.total):
        expected = inv.subtotal + inv.tax
        if abs(expected - inv.total) > tolerance:
            issues.append(
                Issue(
                    "total_mismatch",
                    Severity.ERROR,
                    f"Subtotal {inv.subtotal} + tax {inv.tax} = {expected}, but total is {inv.total}",
                    "total",
                )
            )
        if inv.subtotal > 0 and inv.tax / inv.subtotal > _MAX_REASONABLE_TAX_RATE:
            issues.append(
                Issue("unusual_tax_rate", Severity.WARNING, "Tax is over 50% of subtotal", "tax")
            )
    elif inv.subtotal is not None and inv.total is not None and inv.total < inv.subtotal:
        issues.append(
            Issue("total_mismatch", Severity.ERROR, "Total is smaller than subtotal", "total")
        )
    return issues


def _dates(inv: InvoiceLike, today: date) -> list[Issue]:
    issues: list[Issue] = []
    if inv.invoice_date and inv.invoice_date > today + timedelta(days=1):
        issues.append(
            Issue("future_date", Severity.WARNING, "Invoice date is in the future", "invoice_date")
        )
    issues += _ambiguous_date(inv)
    return issues


def _ambiguous_date(inv: InvoiceLike) -> list[Issue]:
    """Flag numeric dates like 01/05/2025 that read validly as both day/month and month/day.

    Models report such dates with high confidence, so confidence alone never catches a swap.
    A value a human has confirmed (confidence 1.0) is left alone.
    """
    if inv.invoice_date is None or inv.confidence.get("invoice_date", 0.0) >= 1.0:
        return []
    evidence = (getattr(inv, "evidence", None) or {}).get("invoice_date") or ""
    for match in _NUMERIC_DATE.finditer(evidence):
        first, second = int(match.group(1)), int(match.group(3))
        if first <= 12 and second <= 12 and first != second:
            return [
                Issue(
                    "ambiguous_date",
                    Severity.WARNING,
                    f"Date '{match.group(0)}' can be read as day/month or month/day; "
                    f"extracted as {inv.invoice_date.isoformat()}",
                    "invoice_date",
                )
            ]
    return []


def _alnum(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _party_names(inv: InvoiceLike) -> list[Issue]:
    """Flag supplier/customer values that look like an address or like the two parties merged.

    OCR on side-by-side address blocks and LLMs can both return "Acme Jones Ltd" for two companies.
    A value a human has confirmed (confidence 1.0) is left alone.
    """
    issues = []
    names = {"supplier_name": inv.supplier_name, "customer_name": inv.customer_name}
    for field, value in names.items():
        if not value or inv.confidence.get(field, 0.0) >= 1.0:
            continue
        other = names["customer_name" if field == "supplier_name" else "supplier_name"]
        key, other_key = _alnum(value), _alnum(other or "")
        if _ADDRESS_LIKE.search(value):
            reason = "looks like an address"
        elif len(other_key) >= 4 and other_key in key:
            reason = "contains the other party's name"
        else:
            continue
        issues.append(
            Issue(
                "suspect_party_name",
                Severity.WARNING,
                f"{field.replace('_', ' ').capitalize()} '{value}' {reason}",
                field,
            )
        )
    return issues


def _low_confidence(inv: InvoiceLike, threshold: float) -> list[Issue]:
    return [
        Issue(
            "low_confidence",
            Severity.WARNING,
            f"Low extraction confidence for {name.replace('_', ' ')} ({score:.0%})",
            name,
        )
        for name, score in sorted(inv.confidence.items())
        if score < threshold and getattr(inv, name, None) is not None
    ]


def _ocr_quality(ocr_confidence: float | None, minimum: float) -> list[Issue]:
    """Model confidence can't see OCR misreads: the model copies the bad text faithfully and the
    grounding check passes. Low OCR confidence on the invoice's pages is the signal that does."""
    if ocr_confidence is None or minimum <= 0 or ocr_confidence >= minimum:
        return []
    return [
        Issue(
            "low_ocr_confidence",
            Severity.WARNING,
            f"Scanned text was read with low confidence ({ocr_confidence:.0%}); "
            "values may be misread",
        )
    ]
