# Evaluation — `heuristic`

Documents: **60** · OCR engine: `tesseract`

| Metric | Value |
|---|---|
| Overall field accuracy | **98.3%** |
| Missing-value accuracy (returned null when absent) | 100.0% |
| Document success rate | 100.0% |
| Failure rate | 0.0% |
| Invoice detection recall | 100.0% (112/112) |
| Arithmetic error detection recall | 100.0% |
| Arithmetic false-positive rate | 0.0% |
| Time per document (mean / p50 / p95) | 322 / 15 / 1019 ms |
| Time per page (mean) | 320 ms |

## Field accuracy

| Field | Accuracy |
|---|---|
| invoice_number | 98.2% |
| invoice_date | 98.2% |
| supplier_name | 97.3% |
| customer_name | 98.1% |
| subtotal | 97.3% |
| tax | 99.1% |
| total | 98.2% |
| currency | 100.0% |

## By input type

| Type | Docs | Success | Field accuracy | Mean time |
|---|---|---|---|---|
| corrupt | 3 | 100.0% | — | — ms |
| csv | 6 | 100.0% | 100.0% | 10 ms |
| jpg | 6 | 100.0% | 93.5% | 603 ms |
| pdf_digital | 18 | 100.0% | 100.0% | 3 ms |
| pdf_multi | 3 | 100.0% | 100.0% | 12 ms |
| pdf_scanned | 9 | 100.0% | 91.7% | 1005 ms |
| png | 6 | 100.0% | 87.2% | 580 ms |
| tiff | 3 | 100.0% | 100.0% | 620 ms |
| xlsx | 6 | 100.0% | 100.0% | 28 ms |

