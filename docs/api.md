# API

Interactive docs: `http://localhost:8000/docs` (OpenAPI schema in `packages/api-types/openapi.json`).
Every `/api/v1` route needs an `X-API-Key` header.

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/v1/documents` | Upload one or more files (`multipart/form-data`, field `files`). Returns `accepted` + `rejected` |
| `GET` | `/api/v1/documents` | List, filter by `status`, `kind`, filename `q`; paginated |
| `GET` | `/api/v1/documents/{id}` | Full detail: invoices, line items, issues, corrections, job history |
| `GET` | `/api/v1/documents/{id}/status` | Lightweight progress for polling |
| `GET` | `/api/v1/documents/{id}/pages` | Extracted page text, method and OCR confidence |
| `GET` | `/api/v1/documents/{id}/file` | Original file |
| `POST` | `/api/v1/documents/{id}/reprocess` | Re-run the pipeline (409 if already running) |
| `DELETE` | `/api/v1/documents/{id}` | Delete document, results and stored file |
| `GET` | `/api/v1/invoices` | Extracted results; `needs_review=true` is the review queue |
| `GET` | `/api/v1/invoices/{id}` | One invoice |
| `PATCH` | `/api/v1/invoices/{id}` | Manual correction; only sent fields change; re-validates; audited |
| `POST` | `/api/v1/invoices/{id}/approve` | Reviewer accepts as-is |
| `GET` | `/api/v1/jobs` | Processing jobs, filter `status=failed` |
| `POST` | `/api/v1/jobs/reprocess-failed` | Requeue every failed document |
| `GET` | `/api/v1/search` | `q`, `mode=keyword\|semantic\|hybrid`, filters: `supplier`, `customer`, `currency`, `date_from`, `date_to`, `min_total`, `max_total`, `needs_review`, `status` |
| `POST` | `/api/v1/reconcile` | Compare invoices across two document sets |
| `GET` | `/api/v1/stats` | Dashboard counters |
| `GET` | `/health` | Liveness (no auth) |

## Examples

```bash
KEY=dev-key

# Upload a mixed batch
curl -H "X-API-Key: $KEY" \
  -F files=@invoice.pdf -F files=@scan.jpg -F files=@ledger.xlsx \
  http://localhost:8000/api/v1/documents

# Poll
curl -H "X-API-Key: $KEY" http://localhost:8000/api/v1/documents/$ID/status
# {"status":"processing","stage":"ingest","pages_done":350,"pages_total":1000,...}

# Correct a value
curl -X PATCH -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"total": "402.50", "currency": "USD"}' \
  http://localhost:8000/api/v1/invoices/$INVOICE_ID

# Hybrid search with filters
curl -G -H "X-API-Key: $KEY" http://localhost:8000/api/v1/search \
  --data-urlencode "q=toner cartridges" -d supplier=acme -d min_total=100

# PDF vs Excel cross-check
curl -X POST -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"left_document_ids":["<pdf-id>"],"right_document_ids":["<xlsx-id>"]}' \
  http://localhost:8000/api/v1/reconcile
```

## Extraction output

Each invoice is returned as structured JSON. Missing values are `null`, never guessed; each
present value has a confidence and the source snippet it came from:

```json
{
  "invoice_number": "INV-2024-0042",
  "invoice_date": "2024-03-15",
  "supplier_name": "Acme Supplies Ltd",
  "customer_name": null,
  "subtotal": "350.00",
  "tax": "52.50",
  "total": "402.50",
  "currency": "USD",
  "line_items": [{ "position": 1, "description": "Widget A", "quantity": "2.0000", "unit_price": "50.0000", "amount": "100.00" }],
  "confidence": { "invoice_number": 0.98, "total": 0.97, "supplier_name": 0.95 },
  "evidence": { "total": "Total USD 402.50" },
  "needs_review": false,
  "issues": []
}
```

## Validation codes

| Code | Severity | Meaning |
|---|---|---|
| `missing_field` | error for invoice number / total, warning otherwise | Required field not found |
| `total_mismatch` | error | subtotal + tax ≠ total (±0.02) |
| `line_items_sum_mismatch` | error | Line amounts don't add up to the subtotal |
| `line_item_math` | error | quantity × unit price ≠ amount |
| `duplicate_invoice` | error | Same supplier + invoice number already exists |
| `possible_duplicate` | warning | Different number, same supplier + date + total |
| `low_confidence` | warning (forces review) | Field confidence < 0.6 |
| `ambiguous_date` | warning (forces review) | Numeric date such as `03/04/2025` where day and month can't be told apart; cleared once a human corrects the date |
| `suspect_party_name` | warning (forces review) | Supplier or customer looks like an address, or contains the other party's name (merged columns) |
| `missing_field` on `currency` | warning (forces review) | Currency not found; a bare `$` is not assumed to be USD |
| `low_ocr_confidence` | warning (forces review) | Scanned text OCR confidence below `OCR_REVIEW_CONFIDENCE` (worst page of the invoice) |
| `negative_amount` | warning | Probably a credit note |
| `unusual_tax_rate` | warning | Tax > 50% of subtotal |
| `future_date` | warning | Invoice dated in the future |
| `no_invoice_found` | error (document) | Nothing extractable |
