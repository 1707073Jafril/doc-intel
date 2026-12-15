import pytest

from tests.factories import InvoiceSpec, invoice_rows, make_pdf, make_xlsx, render_png

pytestmark = pytest.mark.integration


def upload(client, *files):
    response = client.post(
        "/api/v1/documents",
        files=[("files", (name, data, "application/octet-stream")) for name, data in files],
    )
    assert response.status_code == 202, response.text
    return response.json()


def detail(client, doc_id):
    response = client.get(f"/api/v1/documents/{doc_id}")
    assert response.status_code == 200
    return response.json()


class TestAuth:
    def test_rejects_missing_key(self, client):
        assert client.get("/api/v1/documents", headers={"X-API-Key": ""}).status_code == 401
        assert client.get("/api/v1/stats", headers={"X-API-Key": "nope"}).status_code == 401

    def test_health_is_public(self, client):
        assert client.get("/health", headers={"X-API-Key": ""}).json() == {"status": "ok"}


class TestUploadAndProcessing:
    def test_pdf_end_to_end(self, client, spec):
        body = upload(client, ("invoice.pdf", make_pdf([spec.text()])))
        doc_id = body["accepted"][0]["id"]

        doc = detail(client, doc_id)
        assert doc["status"] == "needs_review"  # heuristic extractor guesses supplier → review
        assert doc["kind"] == "pdf" and doc["page_count"] == 1
        inv = doc["invoices"][0]
        assert inv["invoice_number"] == "INV-2024-0042"
        assert inv["total"] == "402.50"
        assert len(inv["line_items"]) == 2
        assert doc["jobs"][0]["status"] == "succeeded"
        assert set(doc["jobs"][0]["timings_ms"]) >= {"ingest", "extract", "validate", "index"}

        status = client.get(f"/api/v1/documents/{doc_id}/status").json()
        assert status["pages_done"] == status["pages_total"] == 1

        pages = client.get(f"/api/v1/documents/{doc_id}/pages").json()
        assert pages[0]["method"] == "digital"

        file = client.get(f"/api/v1/documents/{doc_id}/file")
        assert file.headers["content-type"] == "application/pdf"
        assert file.content.startswith(b"%PDF")

    def test_multi_invoice_pdf_fans_out_and_segments(self, client):
        pages = [InvoiceSpec(number=f"INV-{i}").text() for i in range(1, 6)]
        doc_id = upload(client, ("batch.pdf", make_pdf(pages)))["accepted"][0]["id"]
        doc = detail(client, doc_id)
        # PAGE_BATCH_SIZE=2 in tests → 3 OCR batches joined by a chord.
        assert doc["page_count"] == 5
        assert [i["invoice_number"] for i in doc["invoices"]] == [f"INV-{i}" for i in range(1, 6)]
        assert [(i["page_start"], i["page_end"]) for i in doc["invoices"]][2] == (3, 3)
        # Different numbers but identical supplier/date/total: a warning, not a hard duplicate.
        codes = {(i["code"], i["severity"]) for i in doc["invoices"][0]["issues"]}
        assert ("possible_duplicate", "warning") in codes
        assert "duplicate_invoice" not in {c for c, _ in codes}

    @pytest.mark.ocr
    def test_scanned_image(self, client, spec):
        doc_id = upload(client, ("scan.png", render_png(spec.text())))["accepted"][0]["id"]
        doc = detail(client, doc_id)
        assert doc["invoices"][0]["total"] == "402.50"
        pages = client.get(f"/api/v1/documents/{doc_id}/pages").json()
        assert pages[0]["method"] == "ocr" and pages[0]["ocr_confidence"] > 0.5

    def test_spreadsheets(self, client):
        frame = invoice_rows()
        body = upload(
            client,
            ("export.xlsx", make_xlsx({"Invoices": frame})),
            ("export.csv", frame.to_csv(index=False).encode()),
        )
        assert len(body["accepted"]) == 2
        for doc in body["accepted"]:
            invoices = detail(client, doc["id"])["invoices"]
            assert {i["invoice_number"] for i in invoices} == {"INV-100", "INV-101"}
            assert all(i["extraction_method"] == "tabular" for i in invoices)

    def test_bad_files_are_rejected_individually(self, client, spec):
        body = upload(
            client,
            ("ok.pdf", make_pdf([spec.text()])),
            ("virus.exe", b"MZ\x90\x00binary"),
            ("empty.pdf", b""),
        )
        assert [d["filename"] for d in body["accepted"]] == ["ok.pdf"]
        assert {r["filename"] for r in body["rejected"]} == {"virus.exe", "empty.pdf"}

    def test_corrupted_pdf_fails_and_can_be_reprocessed(self, client):
        doc_id = upload(client, ("broken.pdf", b"%PDF-1.4\nnot really"))["accepted"][0]["id"]
        doc = detail(client, doc_id)
        assert doc["status"] == "failed"
        assert "Cannot open PDF" in doc["error"]

        failed = client.get("/api/v1/jobs", params={"status": "failed"}).json()
        assert failed[0]["document_id"] == doc_id

        result = client.post("/api/v1/jobs/reprocess-failed").json()
        assert result["requeued"] == 1
        jobs = detail(client, doc_id)["jobs"]
        assert [j["attempt"] for j in jobs] == [1, 2]

    def test_duplicate_invoices_flagged(self, client, spec):
        upload(client, ("a.pdf", make_pdf([spec.text()])))
        doc_id = upload(client, ("b.pdf", make_pdf([spec.text() + "\nCopy"])))["accepted"][0]["id"]
        issues = detail(client, doc_id)["invoices"][0]["issues"]
        assert any(i["code"] == "duplicate_invoice" for i in issues)

    def test_identical_file_links_to_original(self, client, spec):
        data = make_pdf([spec.text()])
        first = upload(client, ("a.pdf", data))["accepted"][0]
        second = upload(client, ("a-again.pdf", data))["accepted"][0]
        assert second["duplicate_of_id"] == first["id"]


class TestTablesAndOcrQuality:
    def test_ruled_table_line_items_survive_the_database_round_trip(self, client):
        from tests.unit.test_ingest import _ruled_invoice_pdf

        doc_id = upload(client, ("t.pdf", _ruled_invoice_pdf(reverse_columns=True)))["accepted"][0][
            "id"
        ]
        items = detail(client, doc_id)["invoices"][0]["line_items"]
        assert [i["description"] for i in items] == ["Widget", "Gadget"]
        assert [i["amount"] for i in items] == ["20.00", "5.50"]

    @pytest.mark.ocr
    def test_low_ocr_confidence_flags_the_invoice_until_approved(self, client, spec, monkeypatch):
        from app.core.config import get_settings

        monkeypatch.setattr(get_settings(), "ocr_review_confidence", 0.9999)
        doc_id = upload(client, ("scan.png", render_png(spec.text())))["accepted"][0]["id"]
        inv = detail(client, doc_id)["invoices"][0]
        assert inv["needs_review"]
        assert "low_ocr_confidence" in {i["code"] for i in inv["issues"]}
        approved = client.post(f"/api/v1/invoices/{inv['id']}/approve").json()
        assert approved["needs_review"] is False


class TestReview:
    def test_correction_revalidates_and_is_audited(self, client):
        bad = InvoiceSpec(total="999.00")
        doc_id = upload(client, ("bad.pdf", make_pdf([bad.text()])))["accepted"][0]["id"]
        inv = detail(client, doc_id)["invoices"][0]
        assert any(i["code"] == "total_mismatch" for i in inv["issues"])

        patched = client.patch(
            f"/api/v1/invoices/{inv['id']}",
            json={"total": "402.50", "supplier_name": "Acme Supplies Ltd"},
        ).json()
        assert patched["total"] == "402.50"
        assert patched["confidence"]["total"] == 1.0
        assert not any(i["code"] == "total_mismatch" for i in patched["issues"])
        assert [c["field"] for c in patched["corrections"]] == ["total"]  # supplier unchanged

        review_queue = client.get("/api/v1/invoices", params={"needs_review": True}).json()
        if patched["needs_review"]:
            approved = client.post(f"/api/v1/invoices/{inv['id']}/approve").json()
            assert approved["reviewed"] and not approved["needs_review"]
        assert review_queue["total"] >= 0
        assert detail(client, doc_id)["status"] == "completed"

    def test_invalid_correction_rejected(self, client, spec):
        doc_id = upload(client, ("a.pdf", make_pdf([spec.text()])))["accepted"][0]["id"]
        inv_id = detail(client, doc_id)["invoices"][0]["id"]
        assert (
            client.patch(f"/api/v1/invoices/{inv_id}", json={"currency": "dollars"}).status_code
            == 422
        )
        assert client.patch(f"/api/v1/invoices/{inv_id}", json={"unknown": 1}).status_code == 422


class TestSearchAndReconcile:
    def test_keyword_search_with_filters(self, client):
        upload(client, ("acme.pdf", make_pdf([InvoiceSpec().text()])))
        upload(
            client,
            (
                "other.pdf",
                make_pdf(
                    [InvoiceSpec(number="X-77", supplier="Initech LLC", customer="Hooli").text()]
                ),
            ),
        )

        hits = client.get("/api/v1/search", params={"q": "Globex", "mode": "keyword"}).json()[
            "hits"
        ]
        assert [h["filename"] for h in hits] == ["acme.pdf"]
        assert "«Globex»" in hits[0]["snippet"]

        hits = client.get(
            "/api/v1/search", params={"mode": "keyword", "customer": "hooli", "min_total": 100}
        ).json()["hits"]
        assert [h["filename"] for h in hits] == ["other.pdf"]

    def test_semantic_search(self, client, requires_pgvector):
        upload(client, ("acme.pdf", make_pdf([InvoiceSpec().text()])))
        hits = client.get(
            "/api/v1/search", params={"q": "widget service fee", "mode": "hybrid"}
        ).json()
        assert hits["hits"][0]["filename"] == "acme.pdf"

    def test_reconcile_pdf_against_excel(self, client):
        pdf = upload(
            client, ("inv.pdf", make_pdf([InvoiceSpec(number="INV-100", total="27.50").text()]))
        )
        xlsx = upload(client, ("ledger.xlsx", make_xlsx({"S": invoice_rows()})))
        report = client.post(
            "/api/v1/reconcile",
            json={
                "left_document_ids": [pdf["accepted"][0]["id"]],
                "right_document_ids": [xlsx["accepted"][0]["id"]],
            },
        ).json()
        assert report["summary"]["matched"] == 1
        assert report["summary"]["only_right"] == 1
        diffs = {d["field"] for d in report["matches"][0]["differences"]}
        assert {"supplier_name", "currency"} <= diffs

    def test_stats(self, client, spec):
        upload(client, ("a.pdf", make_pdf([spec.text()])))
        stats = client.get("/api/v1/stats").json()
        assert stats["invoices"] == 1
        assert sum(stats["documents"].values()) == 1
        assert stats["avg_processing_ms"] is not None
