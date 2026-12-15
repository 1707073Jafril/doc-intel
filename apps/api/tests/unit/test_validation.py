import uuid
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.db.models.enums import Severity
from app.pipeline.validation.reconcile import reconcile
from app.pipeline.validation.rules import needs_review, validate_invoice
from app.schemas.extraction import ExtractedInvoice, ExtractedLineItem


def make(**overrides) -> ExtractedInvoice:
    base = dict(
        invoice_number="INV-1",
        invoice_date=date(2024, 3, 15),
        supplier_name="Acme",
        currency="USD",
        subtotal="350.00",
        tax="52.50",
        total="402.50",
        line_items=[
            ExtractedLineItem(description="A", quantity="2", unit_price="50.00", amount="100.00"),
            ExtractedLineItem(description="B", quantity="1", unit_price="250.00", amount="250.00"),
        ],
        confidence={"total": 0.95, "invoice_number": 0.9},
    )
    base.update(overrides)
    return ExtractedInvoice(**base)


def codes(inv, **kw):
    return {i.code for i in validate_invoice(inv, today=date(2024, 6, 1), **kw)}


def test_clean_invoice_passes():
    issues = validate_invoice(make(), today=date(2024, 6, 1))
    assert issues == []
    assert not needs_review(issues)


def test_missing_fields_severity():
    issues = validate_invoice(make(invoice_number=None, customer_name=None, currency=None))
    by_field = {i.field: i.severity for i in issues if i.code == "missing_field"}
    assert by_field["invoice_number"] == Severity.ERROR
    assert by_field["currency"] == Severity.WARNING
    assert "customer_name" not in by_field  # optional
    assert needs_review(issues)


def test_total_mismatch():
    assert "total_mismatch" in codes(make(total="500.00"))


def test_within_tolerance_is_fine():
    assert "total_mismatch" not in codes(make(total="402.51"))


def test_line_items_dont_add_up():
    assert "line_items_sum_mismatch" in codes(make(subtotal="300.00", total="352.50"))


def test_line_item_arithmetic():
    bad = ExtractedLineItem(description="A", quantity="3", unit_price="50.00", amount="100.00")
    result = codes(make(line_items=[bad], subtotal="100.00", tax="15.00", total="115.00"))
    assert "line_item_math" in result


def test_line_sum_checked_against_total_when_no_subtotal_or_tax():
    inv = make(subtotal=None, tax=None, total="999.00")
    assert "line_items_sum_mismatch" in codes(inv)


def test_negative_and_future_and_tax_rate():
    future = date(2024, 6, 1) + timedelta(days=30)
    result = codes(make(invoice_date=future, subtotal="100", tax="60", total="160", line_items=[]))
    assert {"future_date", "unusual_tax_rate"} <= result
    assert "negative_amount" in codes(
        make(subtotal="-350.00", tax="-52.50", total="-402.50", line_items=[])
    )


def test_low_confidence_flags_review():
    issues = validate_invoice(make(confidence={"total": 0.3}), today=date(2024, 6, 1))
    assert [i.code for i in issues] == ["low_confidence"]
    assert needs_review(issues)


def _inv(number, supplier="Acme Ltd", total="100.00", **kw):
    return SimpleNamespace(
        id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        invoice_number=number,
        invoice_date=kw.get("invoice_date", date(2024, 1, 1)),
        supplier_name=supplier,
        customer_name=kw.get("customer_name"),
        subtotal=None,
        tax=None,
        total=Decimal(total) if total else None,
        currency=kw.get("currency", "USD"),
    )


def test_reconcile_matches_and_diffs():
    left = [_inv("INV-1"), _inv("INV-2", total="50.00"), _inv("INV-3")]
    right = [_inv("inv 1", supplier="ACME"), _inv("INV-2", total="55.00"), _inv("INV-4")]
    report = reconcile(left, right)

    assert report.summary == {
        "matched": 2,
        "consistent": 1,
        "mismatched": 1,
        "only_left": 1,
        "only_right": 1,
    }
    mismatch = next(m for m in report.matches if not m.consistent)
    assert [(d.field, d.left, d.right) for d in mismatch.differences] == [
        ("total", "50.00", "55.00")
    ]


def test_reconcile_prefers_same_supplier():
    left = [_inv("INV-1", supplier="Beta")]
    right = [_inv("INV-1", supplier="Acme"), _inv("INV-1", supplier="Beta Inc")]
    report = reconcile(left, right)
    assert report.matches[0].right_id == right[1].id


class TestAmbiguousDate:
    @staticmethod
    def check(evidence, confidence=0.85, **kw):
        inv = make(
            invoice_date=date(2025, 5, 1),
            evidence={"invoice_date": evidence},
            confidence={"invoice_date": confidence},
            **kw,
        )
        issues = validate_invoice(inv, today=date(2025, 12, 1))
        return issues, needs_review(issues)

    def test_numeric_day_month_ambiguity_goes_to_review(self):
        issues, review = self.check("Date: 01/05/2025")
        assert [i.code for i in issues] == ["ambiguous_date"] and review
        assert issues[0].field == "invoice_date" and "2025-05-01" in issues[0].message

    def test_dotted_dashed_and_two_digit_year_also_flagged(self):
        for text in ("Invoice Date 01.05.2025", "Date: 1-5-25", "02/04/2025"):
            assert self.check(text)[1], text

    def test_unambiguous_forms_are_not_flagged(self):
        for text in (
            "Date: 13/05/2025",  # day > 12
            "Date: 05/13/2025",  # month > 12
            "Date: 05/05/2025",  # same either way
            "Invoice Date: 2025-05-01",  # ISO
            "Invoice Date: 01 May 2025",  # month name
            "Date: May 1, 2025",
            "Sheet1!row 2, column 'Date'",
            "",
        ):
            assert not self.check(text)[1], text

    def test_human_confirmed_date_is_left_alone(self):
        assert not self.check("Date: 01/05/2025", confidence=1.0)[1]

    def test_no_evidence_no_issue(self):
        inv = make(invoice_date=date(2025, 5, 1))
        assert validate_invoice(inv, today=date(2025, 12, 1)) == []


class TestOcrQuality:
    @staticmethod
    def run(conf, minimum=0.9):
        issues = validate_invoice(
            make(), today=date(2024, 6, 1), ocr_confidence=conf, min_ocr_confidence=minimum
        )
        return issues, needs_review(issues)

    def test_low_ocr_confidence_goes_to_review(self):
        issues, review = self.run(0.85)
        assert [i.code for i in issues] == ["low_ocr_confidence"] and review
        assert issues[0].severity == Severity.WARNING and "85%" in issues[0].message

    def test_good_missing_or_disabled_ocr_confidence_is_fine(self):
        assert self.run(0.95) == ([], False)
        assert self.run(None) == ([], False)
        assert self.run(0.1, minimum=0.0) == ([], False)

    def test_pages_ocr_confidence_takes_the_worst_page_of_the_invoice(self):
        from app.db.models.enums import PageMethod
        from app.pipeline.orchestrator import pages_ocr_confidence
        from app.pipeline.types import PageText

        pages = [
            PageText(1, "", PageMethod.OCR, ocr_confidence=0.95),
            PageText(2, "", PageMethod.OCR, ocr_confidence=0.8),
            PageText(3, "", PageMethod.DIGITAL),
            PageText(4, "", PageMethod.OCR, ocr_confidence=0.5),
        ]
        assert pages_ocr_confidence(pages, 1, 2) == 0.8
        assert pages_ocr_confidence(pages, 3, 3) is None


class TestPartyNames:
    @staticmethod
    def run(**kw):
        issues = [
            i
            for i in validate_invoice(make(**kw), today=date(2024, 6, 1))
            if i.code == "suspect_party_name"
        ]
        return issues

    @pytest.mark.parametrize(
        "value",
        ["95607 Sharon Walk Suite 213", "Hall Knolls Apt. 321 New Luisside", "Wustad, NC 65483"],
    )
    def test_address_in_a_name_field_goes_to_review(self, value):
        issues = self.run(customer_name=value)
        assert [i.field for i in issues] == ["customer_name"]
        assert needs_review(issues)

    def test_merged_party_names_are_flagged(self):
        issues = self.run(
            supplier_name="Charles-Parsons Jacobs, Patterson and Church",
            customer_name="Jacobs, Patterson and Church",
        )
        assert [i.field for i in issues] == ["supplier_name"]

    def test_clean_names_and_confirmed_values_are_fine(self):
        assert self.run(customer_name="Globex Corporation") == []
        assert self.run(customer_name="3M Company") == []
        confirmed = self.run(customer_name="12 Main Street", confidence={"customer_name": 1.0})
        assert confirmed == []


def test_missing_currency_goes_to_review_but_other_warnings_do_not():
    missing_currency = validate_invoice(make(currency=None), today=date(2024, 6, 1))
    assert needs_review(missing_currency)
    missing_date = validate_invoice(make(invoice_date=None), today=date(2024, 6, 1))
    assert [i.field for i in missing_date] == ["invoice_date"]
    assert not needs_review(missing_date)
