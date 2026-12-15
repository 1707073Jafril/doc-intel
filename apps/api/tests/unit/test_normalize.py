from datetime import date
from decimal import Decimal

import pytest

from app.pipeline.normalize import (
    invoice_number_key,
    parse_amount,
    parse_currency,
    parse_date,
    supplier_key,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1,234.56", "1234.56"),
        ("1.234,56", "1234.56"),
        ("$ 99.90", "99.90"),
        ("€1 000,00", "1000.00"),
        ("(12.00)", "-12.00"),
        ("-5.5", "-5.5"),
        ("1,000", "1000"),
        (42, "42"),
        (12.5, "12.5"),
    ],
)
def test_parse_amount(raw, expected):
    assert parse_amount(raw) == Decimal(expected)


@pytest.mark.parametrize("raw", [None, "", "N/A", "abc", True])
def test_parse_amount_rejects_garbage(raw):
    assert parse_amount(raw) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2024-03-15", date(2024, 3, 15)),
        ("15/03/2024", date(2024, 3, 15)),
        ("March 15th, 2024", date(2024, 3, 15)),
        ("15 Mar 2024", date(2024, 3, 15)),
        ("15.03.2024", date(2024, 3, 15)),
    ],
)
def test_parse_date(raw, expected):
    assert parse_date(raw) == expected


def test_parse_date_rejects_implausible_years():
    assert parse_date("01/01/1850") is None
    assert parse_date("not a date") is None


def test_parse_currency():
    assert parse_currency("usd") == "USD"
    assert parse_currency("€") == "EUR"
    assert parse_currency("dollars") is None
    assert parse_currency(None, context="Total BDT 5,000") == "BDT"
    assert parse_currency(None, context="Total £50.00") == "GBP"


def test_keys_ignore_formatting_and_legal_suffixes():
    assert invoice_number_key("INV-2024/0042") == invoice_number_key("inv 2024 0042") == "20240042"
    assert supplier_key("ACME Supplies Ltd.") == supplier_key("Acme Supplies") == "acme supplies"
    assert invoice_number_key(None) is None
