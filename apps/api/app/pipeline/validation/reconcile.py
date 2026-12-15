"""Cross-document verification: PDF vs PDF, PDF vs Excel, etc.

Invoices are matched on normalised invoice number (and supplier when both sides have one),
then key fields are compared.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Protocol

from app.pipeline.normalize import invoice_number_key, supplier_key

COMPARED_FIELDS = (
    "invoice_date",
    "supplier_name",
    "customer_name",
    "subtotal",
    "tax",
    "total",
    "currency",
)
_MONEY = {"subtotal", "tax", "total"}


class Reconcilable(Protocol):
    id: object
    document_id: object
    invoice_number: str | None
    invoice_date: date | None
    supplier_name: str | None
    customer_name: str | None
    subtotal: Decimal | None
    tax: Decimal | None
    total: Decimal | None
    currency: str | None


@dataclass(slots=True)
class FieldDiff:
    field: str
    left: str | None
    right: str | None


@dataclass(slots=True)
class Match:
    invoice_number: str
    left_id: object
    right_id: object
    differences: list[FieldDiff] = field(default_factory=list)

    @property
    def consistent(self) -> bool:
        return not self.differences


@dataclass(slots=True)
class ReconcileReport:
    matches: list[Match]
    only_left: list[object]
    only_right: list[object]

    @property
    def summary(self) -> dict[str, int]:
        return {
            "matched": len(self.matches),
            "consistent": sum(m.consistent for m in self.matches),
            "mismatched": sum(not m.consistent for m in self.matches),
            "only_left": len(self.only_left),
            "only_right": len(self.only_right),
        }


def reconcile(
    left: Sequence[Reconcilable],
    right: Sequence[Reconcilable],
    tolerance: Decimal = Decimal("0.02"),
) -> ReconcileReport:
    right_by_key: dict[str, list[Reconcilable]] = {}
    for inv in right:
        if key := invoice_number_key(inv.invoice_number):
            right_by_key.setdefault(key, []).append(inv)

    matches: list[Match] = []
    matched_right: set[int] = set()
    only_left: list[object] = []

    for inv in left:
        candidates = right_by_key.get(invoice_number_key(inv.invoice_number) or "", [])
        candidates = [c for c in candidates if id(c) not in matched_right]
        partner = _pick(inv, candidates)
        if partner is None:
            only_left.append(inv.id)
            continue
        matched_right.add(id(partner))
        matches.append(
            Match(
                invoice_number=inv.invoice_number or "",
                left_id=inv.id,
                right_id=partner.id,
                differences=_compare(inv, partner, tolerance),
            )
        )

    only_right = [inv.id for inv in right if id(inv) not in matched_right]
    return ReconcileReport(matches, only_left, only_right)


def _pick(inv: Reconcilable, candidates: list[Reconcilable]) -> Reconcilable | None:
    if not candidates:
        return None
    key = supplier_key(inv.supplier_name)
    for c in candidates:
        if key and supplier_key(c.supplier_name) == key:
            return c
    return candidates[0]


def _compare(a: Reconcilable, b: Reconcilable, tolerance: Decimal) -> list[FieldDiff]:
    diffs = []
    for name in COMPARED_FIELDS:
        left, right = getattr(a, name), getattr(b, name)
        if left is None and right is None:
            continue
        if name in _MONEY and left is not None and right is not None:
            same = abs(Decimal(left) - Decimal(right)) <= tolerance
        elif name in {"supplier_name", "customer_name"}:
            same = supplier_key(left) == supplier_key(right)
        else:
            same = left == right
        if not same:
            diffs.append(FieldDiff(name, _fmt(left), _fmt(right)))
    return diffs


def _fmt(value: object) -> str | None:
    return None if value is None else str(value)
