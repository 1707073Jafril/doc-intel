"""Failure scenarios: bad inputs, unavailable dependencies, partial failures."""

import io
import zipfile

import pymupdf
import pytest

from app.core.errors import CorruptedFile, UnsupportedFile
from app.pipeline.extraction.extractor import InvoiceExtractor
from app.pipeline.extraction.llm_client import LlmError
from app.pipeline.orchestrator import process_bytes
from tests.factories import make_pdf, make_scanned_pdf
from tests.unit.test_ingest import StubOcr


@pytest.mark.parametrize(
    ("data", "name", "error"),
    [
        (b"", "empty.pdf", CorruptedFile),
        (b"%PDF-1.7 truncated", "bad.pdf", CorruptedFile),
        (b"\x89PNG\r\n\x1a\n\x00\x00garbage", "bad.png", CorruptedFile),
        (b"PK\x03\x04garbage", "bad.xlsx", CorruptedFile),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1garbage", "bad.xls", CorruptedFile),
        (b"GIF89a....", "anim.gif", UnsupportedFile),
    ],
)
def test_corrupted_inputs_raise_clean_errors(data, name, error, heuristic):
    with pytest.raises(error):
        process_bytes(data, name, extractor=heuristic, ocr=StubOcr())


def test_zip_that_is_not_a_workbook(heuristic):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("hello.txt", "hi")
    with pytest.raises(UnsupportedFile):
        process_bytes(buf.getvalue(), "fake.xlsx", extractor=heuristic)


def test_blank_pdf_yields_no_invoices(heuristic):
    doc = pymupdf.open()
    doc.new_page()
    result = process_bytes(doc.tobytes(), "blank.pdf", extractor=heuristic, ocr=StubOcr())
    assert result.invoices == [] or result.invoices[0].invoice_number is None


def test_scanned_page_with_unreadable_text_is_flagged(heuristic):
    result = process_bytes(make_scanned_pdf(["x"]), "noise.pdf", extractor=heuristic, ocr=StubOcr())
    issues = {i.code for i in result.issues[0]}
    assert "missing_field" in issues


class ExplodingLlm:
    model = "broken"

    def extract(self, text):
        raise LlmError("upstream 529 overloaded")


def test_llm_errors_propagate_for_retry(spec):
    with pytest.raises(LlmError):
        process_bytes(make_pdf([spec.text()]), "a.pdf", extractor=InvoiceExtractor(ExplodingLlm()))


@pytest.mark.integration
def test_llm_outage_marks_job_failed(client, spec, monkeypatch):
    from app.tasks import process_document as tasks

    monkeypatch.setattr(tasks, "get_extractor", lambda: InvoiceExtractor(ExplodingLlm()))
    response = client.post(
        "/api/v1/documents",
        files=[("files", ("a.pdf", make_pdf([spec.text()]), "application/pdf"))],
    )
    doc_id = response.json()["accepted"][0]["id"]
    doc = client.get(f"/api/v1/documents/{doc_id}").json()
    assert doc["status"] == "failed"
    assert "LLM extraction failed" in doc["error"]


def test_one_bad_page_does_not_sink_document(spec, monkeypatch):
    from app.pipeline.ingest import pdf as pdf_ingest

    original = pymupdf.Page.get_text

    def flaky(self, *args, **kwargs):
        if self.number == 1:
            raise RuntimeError("page tree damaged")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(pymupdf.Page, "get_text", flaky)
    pages = pdf_ingest.extract_pages(
        make_pdf([spec.text(), "two " * 20, "three " * 20]), None, StubOcr()
    )
    assert [p.page_number for p in pages] == [1, 2, 3]
    assert pages[1].text == "" and pages[1].ocr_confidence == 0.0
    assert "INV-2024-0042" in pages[0].text
