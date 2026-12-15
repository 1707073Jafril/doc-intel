from decimal import Decimal

import pandas as pd
import pymupdf
import pytest

from app.core.errors import CorruptedFile
from app.db.models.enums import PageMethod
from app.pipeline.ingest import pdf as pdf_ingest
from app.pipeline.ingest import spreadsheet
from app.pipeline.ocr import OcrResult
from tests.factories import invoice_rows, make_pdf, make_scanned_pdf, make_xlsx


class StubOcr:
    name = "stub"

    def __init__(self):
        self.calls = 0

    def recognize(self, image):
        self.calls += 1
        return OcrResult(text=f"ocr text {image.shape}", confidence=0.9)


def test_digital_pdf_skips_ocr(spec):
    ocr = StubOcr()
    pages = pdf_ingest.extract_pages(make_pdf([spec.text(), "Page two " * 10]), None, ocr)
    assert [p.page_number for p in pages] == [1, 2]
    assert all(p.method == PageMethod.DIGITAL for p in pages)
    assert "INV-2024-0042" in pages[0].text
    assert ocr.calls == 0


def test_scanned_pages_go_through_ocr(spec):
    ocr = StubOcr()
    pages = pdf_ingest.extract_pages(make_scanned_pdf([spec.text()]), None, ocr, dpi=72)
    assert pages[0].method == PageMethod.OCR
    assert pages[0].ocr_confidence == 0.9
    assert ocr.calls == 1


def test_page_subset(spec):
    data = make_pdf([f"page {i} " * 10 for i in range(1, 6)])
    pages = pdf_ingest.extract_pages(data, [2, 4], StubOcr())
    assert [p.page_number for p in pages] == [2, 4]
    assert pdf_ingest.count_pages(data) == 5


def test_corrupted_and_protected_pdfs():
    with pytest.raises(CorruptedFile):
        pdf_ingest.count_pages(b"%PDF-1.7\n garbage that is not a pdf")

    doc = pymupdf.open()
    doc.new_page().insert_text((50, 50), "secret")
    locked = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="pw")
    with pytest.raises(CorruptedFile, match="password"):
        pdf_ingest.count_pages(locked)


def test_xlsx_multiple_sheets_and_title_rows():
    titled = pd.DataFrame([["Q1 invoice export", None], ["Invoice No", "Total"], ["A-1", "10.00"]])
    data = make_xlsx({"Main": invoice_rows(), "Titled": titled, "Empty": pd.DataFrame()})
    sheets = spreadsheet.read_sheets(data, "xlsx")

    assert [s.name for s in sheets] == ["Main", "Titled"]  # empty sheet dropped
    assert list(sheets[1].frame.columns) == ["Invoice No", "Total"]  # title row skipped
    assert sheets[1].frame.iloc[0].tolist() == ["A-1", "10.00"]


def test_csv_with_semicolons_and_latin1():
    raw = "Invoice No;Supplier;Total\nX-1;Café Ltd;12,50\n".encode("latin-1")
    sheet = spreadsheet.read_sheets(raw, "csv")[0]
    assert list(sheet.frame.columns) == ["Invoice No", "Supplier", "Total"]
    assert sheet.frame.iloc[0]["Supplier"] == "Café Ltd"


def test_sheet_text_is_bounded():
    frame = pd.DataFrame({"a": range(1000)})
    text = spreadsheet.frame_to_text(frame, max_rows=10)
    assert text.count("\n") == 11
    assert "990 more rows" in text


def test_broken_spreadsheet():
    with pytest.raises(CorruptedFile):
        spreadsheet.read_sheets(b"PK\x03\x04 broken zip", "xlsx")


def _ruled_invoice_pdf(reverse_columns: bool = False) -> bytes:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 60), "INVOICE  Invoice No: T-100  Date: 2025-03-01", fontsize=11)
    rows = [
        ["Description", "Qty", "Unit Price", "Amount"],
        ["Widget", "2", "10.00", "20.00"],
        ["Gadget", "1", "5.50", "5.50"],
    ]
    if reverse_columns:  # amount first: a layout the text-based line parser can't read
        rows = [list(reversed(r)) for r in rows]
    x, y, w, h = 50, 100, [90, 90, 60, 200] if reverse_columns else [200, 60, 90, 90], 24
    for r, row in enumerate(rows):
        cx = x
        for c, cell in enumerate(row):
            rect = pymupdf.Rect(cx, y + r * h, cx + w[c], y + (r + 1) * h)
            page.draw_rect(rect, width=0.8)
            page.insert_text((cx + 4, y + r * h + 16), cell, fontsize=10)
            cx += w[c]
    page.insert_text((50, 200), "Subtotal 25.50   Tax 2.55   Total USD 28.05", fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


class TestPdfTables:
    def test_ruled_table_is_extracted_on_digital_pages(self):
        from app.pipeline.ingest.pdf import extract_pages
        from app.pipeline.ocr import get_ocr_engine

        pages = extract_pages(_ruled_invoice_pdf(), None, get_ocr_engine())
        assert pages[0].tables and pages[0].tables[0][0] == [
            "Description", "Qty", "Unit Price", "Amount"
        ]  # fmt: skip

    def test_table_rows_become_line_items(self):
        from app.pipeline.extraction.tabular import line_items_from_tables

        table = [
            ["Description", "Qty", "Unit Price", "Total"],
            ["Widget", "2", "10.00", "20.00"],
            ["", "", "", ""],
            ["Gadget", "1", "5.50", "5.50"],
        ]
        items = line_items_from_tables([table])
        assert [(i.description, i.quantity, i.amount) for i in items] == [
            ("Widget", Decimal("2"), Decimal("20.00")),
            ("Gadget", Decimal("1"), Decimal("5.50")),
        ]

    def test_tables_without_line_item_headers_are_ignored(self):
        from app.pipeline.extraction.tabular import line_items_from_tables

        assert line_items_from_tables([[["Bank", "IBAN"], ["X", "Y"]]]) == []

    def test_plain_text_pdf_has_no_tables(self):
        import pymupdf

        from app.pipeline.ingest.pdf import extract_pages
        from app.pipeline.ocr import get_ocr_engine

        doc = pymupdf.open()
        doc.new_page().insert_text((50, 60), "Invoice No: A-1 " * 6, fontsize=11)
        pages = extract_pages(doc.tobytes(), None, get_ocr_engine())
        assert pages[0].tables == []

    def test_attach_tables_restores_tables_on_rebuilt_pages(self):
        from app.db.models.enums import PageMethod
        from app.pipeline.ingest.pdf import attach_tables
        from app.pipeline.types import PageText

        pages = [PageText(1, "text " * 20, PageMethod.DIGITAL), PageText(2, "", PageMethod.OCR)]
        attach_tables(_ruled_invoice_pdf(), pages[:1])
        assert pages[0].tables and pages[1].tables == []
