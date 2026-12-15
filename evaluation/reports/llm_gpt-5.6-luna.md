# Evaluation — `llm:gpt-5.6-luna`

Documents: **60** · OCR engine: `tesseract`

| Metric | Value |
|---|---|
| Overall field accuracy | **98.1%** |
| Missing-value accuracy (returned null when absent) | 100.0% |
| Document success rate | 100.0% |
| Failure rate | 0.0% |
| Invoice detection recall | 100.0% (112/112) |
| Arithmetic error detection recall | 100.0% |
| Arithmetic false-positive rate | 1.2% |
| Time per document (mean / p50 / p95) | 3217 / 3376 / 5258 ms |
| Time per page (mean) | 2824 ms |

## Field accuracy

| Field | Accuracy |
|---|---|
| invoice_number | 98.2% |
| invoice_date | 96.4% |
| supplier_name | 97.3% |
| customer_name | 99.0% |
| subtotal | 98.2% |
| tax | 98.2% |
| total | 98.2% |
| currency | 99.1% |

## By input type

| Type | Docs | Success | Field accuracy | Mean time |
|---|---|---|---|---|
| corrupt | 3 | 100.0% | — | — ms |
| csv | 6 | 100.0% | 100.0% | 8 ms |
| jpg | 6 | 100.0% | 93.5% | 3931 ms |
| pdf_digital | 18 | 100.0% | 98.6% | 3108 ms |
| pdf_multi | 3 | 100.0% | 100.0% | 6491 ms |
| pdf_scanned | 9 | 100.0% | 88.9% | 4286 ms |
| png | 6 | 100.0% | 91.5% | 3560 ms |
| tiff | 3 | 100.0% | 100.0% | 3981 ms |
| xlsx | 6 | 100.0% | 100.0% | 2070 ms |

