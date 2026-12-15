"""Comparison logic for the evaluation. Kept separate so it can be unit tested."""

from decimal import Decimal

from app.pipeline.normalize import invoice_number_key, parse_amount, parse_date, supplier_key
from app.schemas.extraction import ExtractedInvoice

FIELDS = (
    "invoice_number", "invoice_date", "supplier_name", "customer_name",
    "subtotal", "tax", "total", "currency",
)  # fmt: skip
_MONEY = {"subtotal", "tax", "total"}
_NAMES = {"supplier_name", "customer_name"}


def match_invoices(expected: list[dict], predicted: list[ExtractedInvoice]):
    """Pair each labelled invoice with a prediction: by invoice number first, then by position."""
    remaining = list(predicted)
    pairs = []
    for i, truth in enumerate(expected):
        key = invoice_number_key(truth["invoice_number"])
        hit = next((p for p in remaining if invoice_number_key(p.invoice_number) == key), None)
        if hit is None and i < len(predicted) and predicted[i] in remaining:
            hit = predicted[i]
        if hit is not None:
            remaining.remove(hit)
        pairs.append((truth, hit, i))
    return pairs


def compare_invoice(
    truth: dict, predicted: ExtractedInvoice | None
) -> dict[str, tuple[bool, bool]]:
    """field → (value present in document, prediction correct)."""
    scores = {}
    for name in FIELDS:
        expected = truth.get(name)
        actual = getattr(predicted, name) if predicted else None
        present = expected not in (None, "")
        if not present:
            scores[name] = (False, actual is None)
        else:
            scores[name] = (True, actual is not None and _equal(name, expected, actual))
    return scores


def _equal(name: str, expected, actual) -> bool:
    if name in _MONEY:
        return parse_amount(expected) == Decimal(actual)
    if name == "invoice_date":
        return parse_date(expected) == actual
    if name in _NAMES:
        return supplier_key(expected) == supplier_key(actual)
    if name == "invoice_number":
        return invoice_number_key(expected) == invoice_number_key(actual)
    return str(expected).upper() == str(actual).upper()


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    k = (len(ordered) - 1) * pct / 100
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)
