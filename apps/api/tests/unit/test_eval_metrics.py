import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "evaluation"))

from metrics import compare_invoice, match_invoices, percentile  # noqa: E402

from app.schemas.extraction import ExtractedInvoice  # noqa: E402

TRUTH = {
    "invoice_number": "INV-1",
    "invoice_date": "2024-03-15",
    "supplier_name": "Acme Ltd",
    "customer_name": None,
    "subtotal": "100.00",
    "tax": "10.00",
    "total": "110.00",
    "currency": "USD",
}


def test_compare_counts_correct_nulls_separately():
    pred = ExtractedInvoice(
        invoice_number="inv 1", invoice_date="15/03/2024", supplier_name="ACME",
        subtotal="100", tax="10", total="111", currency="usd",
    )  # fmt: skip
    scores = compare_invoice(TRUTH, pred)
    assert scores["invoice_number"] == (True, True)
    assert scores["supplier_name"] == (True, True)
    assert scores["total"] == (True, False)
    assert scores["customer_name"] == (False, True)  # absent and not invented


def test_invented_value_is_wrong():
    pred = ExtractedInvoice(customer_name="Someone")
    assert compare_invoice(TRUTH, pred)["customer_name"] == (False, False)


def test_matching_prefers_invoice_number():
    a, b = ExtractedInvoice(invoice_number="B"), ExtractedInvoice(invoice_number="A")
    pairs = match_invoices([{"invoice_number": "A"}, {"invoice_number": "B"}], [a, b])
    assert [p.invoice_number for _, p, _ in pairs] == ["A", "B"]


def test_percentile():
    assert percentile([1, 2, 3, 4], 50) == 2.5
    assert percentile([5], 95) == 5
