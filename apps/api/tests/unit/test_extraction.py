from datetime import date
from decimal import Decimal

import pytest

from app.db.models.enums import PageMethod
from app.pipeline.extraction.extractor import (
    UNGROUNDED_CONFIDENCE,
    InvoiceExtractor,
    from_tool_output,
    truncate,
)
from app.pipeline.extraction.heuristic import extract_heuristic
from app.pipeline.extraction.segmenter import segment_pages
from app.pipeline.extraction.tabular import extract_from_sheet, map_columns
from app.pipeline.types import PageText, Sheet
from tests.factories import InvoiceSpec, invoice_rows


def field(value, confidence=0.95, evidence=None):
    return {"value": value, "confidence": confidence, "evidence": evidence}


class FakeLlm:
    model = "fake-1"

    def __init__(self, output):
        self.output = output
        self.prompts: list[str] = []

    def extract(self, text):
        self.prompts.append(text)
        return self.output


def full_output(**overrides):
    out = {
        "invoice_number": field("INV-2024-0042", evidence="Invoice No: INV-2024-0042"),
        "invoice_date": field("2024-03-15", evidence="Invoice Date: 15/03/2024"),
        "supplier_name": field("Acme Supplies Ltd", evidence="Acme Supplies Ltd"),
        "customer_name": field("Globex Corporation", evidence="Bill To: Globex Corporation"),
        "subtotal": field("350.00", evidence="Subtotal 350.00"),
        "tax": field("52.50", evidence="VAT 15% 52.50"),
        "total": field("402.50", evidence="Total USD 402.50"),
        "currency": field("USD", evidence="USD 402.50"),
        "line_items": [
            {"description": "Widget A", "quantity": "2", "unit_price": "50.00", "amount": "100.00"}
        ],
    }
    out.update(overrides)
    return out


class TestLlmExtraction:
    def test_parses_tool_output(self, spec):
        inv = InvoiceExtractor(FakeLlm(full_output())).extract(spec.text())
        assert inv.invoice_number == "INV-2024-0042"
        assert inv.invoice_date == date(2024, 3, 15)
        assert inv.total == Decimal("402.50")
        assert inv.line_items[0].amount == Decimal("100.00")
        assert inv.method == "llm:fake-1"
        assert inv.confidence["total"] == 0.95

    def test_missing_values_stay_missing(self, spec):
        out = full_output(tax=field(None, 0), customer_name=field(None, 0))
        inv = InvoiceExtractor(FakeLlm(out)).extract(spec.text())
        assert inv.tax is None and inv.customer_name is None
        assert "tax" not in inv.confidence

    def test_hallucinated_values_lose_confidence(self, spec):
        out = full_output(
            invoice_number=field("INV-9999", 0.99, evidence="Invoice No: INV-9999"),
            total=field("1000.00", 0.99, evidence=None),
        )
        inv = InvoiceExtractor(FakeLlm(out)).extract(spec.text())
        assert inv.confidence["invoice_number"] == UNGROUNDED_CONFIDENCE
        assert inv.confidence["total"] == UNGROUNDED_CONFIDENCE
        assert inv.confidence["subtotal"] == 0.95  # grounded values untouched

    def test_unparseable_values_are_dropped(self):
        inv = from_tool_output(full_output(total=field("N/A", 0.9), currency=field("dollars")), "x")
        assert inv.total is None and "total" not in inv.confidence
        assert inv.currency is None

    def test_empty_text_skips_llm(self):
        llm = FakeLlm(full_output())
        inv = InvoiceExtractor(llm).extract("   ")
        assert llm.prompts == [] and inv.invoice_number is None

    def test_long_documents_keep_head_and_tail(self):
        text = "HEAD " + "x" * 10_000 + " TAIL-TOTAL"
        short = truncate(text, 1000)
        assert len(short) < 1100
        assert short.startswith("HEAD") and short.endswith("TAIL-TOTAL")


class TestHeuristic:
    def test_extracts_labelled_fields(self, spec):
        inv = extract_heuristic(spec.text())
        assert inv.invoice_number == "INV-2024-0042"
        assert inv.invoice_date == date(2024, 3, 15)
        assert (inv.subtotal, inv.tax, inv.total) == (
            Decimal("350.00"),
            Decimal("52.50"),
            Decimal("402.50"),
        )
        assert inv.customer_name == "Globex Corporation"
        assert inv.supplier_name == "Acme Supplies Ltd"
        assert inv.currency == "USD"
        assert len(inv.line_items) == 2

    def test_does_not_invent_missing_fields(self):
        inv = extract_heuristic("Some letter\nThanks for your business\nRegards")
        assert inv.invoice_number is None
        assert inv.total is None
        assert inv.invoice_date is None

    def test_due_date_is_not_invoice_date(self):
        inv = extract_heuristic("Invoice No: A-123\nDue Date: 01/04/2024\nDate: 01/03/2024")
        assert inv.invoice_date == date(2024, 3, 1)


class TestTabular:
    def test_column_mapping(self):
        mapping = map_columns(["Inv No.", "Vendor Name", "Due Date", "Invoice Date", "Grand Total"])
        assert mapping["invoice_number"] == "Inv No."
        assert mapping["supplier_name"] == "Vendor Name"
        assert mapping["invoice_date"] == "Invoice Date"
        assert mapping["total"] == "Grand Total"

    def test_groups_line_items_by_invoice(self):
        invoices = extract_from_sheet(Sheet("Main", invoice_rows()), page_number=1)
        assert [i.invoice_number for i in invoices] == ["INV-100", "INV-101"]
        first = invoices[0]
        assert first.total == Decimal("27.50")
        assert first.currency == "EUR"
        assert len(first.line_items) == 1  # second row has no line data
        assert first.evidence["total"].startswith("Main!row 2")

    def test_non_invoice_sheet_returns_none(self):
        import pandas as pd

        assert extract_from_sheet(Sheet("x", pd.DataFrame({"Name": ["a"], "Age": [3]})), 1) is None


class TestSegmenter:
    @staticmethod
    def page(n, text):
        return PageText(n, text, PageMethod.DIGITAL)

    def test_splits_on_new_invoice_numbers(self):
        a, b = InvoiceSpec(number="INV-1"), InvoiceSpec(number="INV-2")
        pages = [
            self.page(1, a.text()),
            self.page(2, "Terms and conditions continued"),
            self.page(3, b.text()),
        ]
        segments = segment_pages(pages)
        assert [(s.start, s.end) for s in segments] == [(1, 2), (3, 3)]

    def test_repeated_header_stays_together(self):
        a = InvoiceSpec(number="INV-7").text()
        segments = segment_pages([self.page(1, a), self.page(2, a + "\nPage 2 of 2")])
        assert len(segments) == 1

    def test_blank_pages_dropped(self):
        assert segment_pages([self.page(1, "  ")]) == []


@pytest.mark.parametrize("bad", ["", "\n\n"])
def test_heuristic_handles_empty(bad):
    assert extract_heuristic(bad).missing_fields()


class TestOpenAIClient:
    def _client(self, response=None, error=None):
        from types import SimpleNamespace

        from app.pipeline.extraction.llm_client import OpenAIClient

        class _Completions:
            def create(self, **kwargs):
                self.kwargs = kwargs
                if error:
                    raise error
                return response

        client = OpenAIClient.__new__(OpenAIClient)
        client._openai = SimpleNamespace(
            APIConnectionError=ConnectionError, APIStatusError=RuntimeError
        )
        client.model = "m"
        client._reasoning_effort = "none"
        completions = _Completions()
        client._client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        return client, completions

    @staticmethod
    def _response(arguments):
        from types import SimpleNamespace as N

        call = N(function=N(arguments=arguments))
        return N(choices=[N(message=N(tool_calls=[call]))])

    def test_returns_parsed_tool_arguments_and_forces_the_tool(self):
        client, comp = self._client(self._response('{"total": {"value": "1.00"}}'))
        assert client.extract("text") == {"total": {"value": "1.00"}}
        assert comp.kwargs["tool_choice"]["function"]["name"] == "record_invoice"
        assert comp.kwargs["temperature"] == 0
        assert comp.kwargs["reasoning_effort"] == "none"

    def test_malformed_arguments_raise_llm_error(self):
        from app.pipeline.extraction.llm_client import LlmError

        client, _ = self._client(self._response("{not json"))
        with pytest.raises(LlmError):
            client.extract("text")

    def test_missing_tool_call_raises_llm_error(self):
        from types import SimpleNamespace as N

        from app.pipeline.extraction.llm_client import LlmError

        client, _ = self._client(N(choices=[N(message=N(tool_calls=None))]))
        with pytest.raises(LlmError):
            client.extract("text")

    def test_api_errors_become_llm_error(self):
        from app.pipeline.extraction.llm_client import LlmError

        client, _ = self._client(error=ConnectionError("down"))
        with pytest.raises(LlmError):
            client.extract("text")


def test_use_llm_requires_the_selected_providers_settings():
    from app.core.config import Settings

    def make(**kw):
        keys = {"anthropic_api_key": None, "openai_api_key": None, "openai_model": None}
        return Settings(**{**keys, **kw})

    assert not make(llm_provider="openai", openai_api_key="k", openai_model=None).use_llm
    assert make(llm_provider="openai", openai_api_key="k", openai_model="m").use_llm
    assert not make(llm_provider="openai", anthropic_api_key="a").use_llm
    assert make(llm_provider="anthropic", anthropic_api_key="a").use_llm
