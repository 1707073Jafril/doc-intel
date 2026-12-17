# Architecture

![Architecture diagram](architecture.svg)

```mermaid
flowchart LR
    U[Browser] -->|HTTPS| W[Next.js web<br/>/api/backend proxy<br/>holds API key]
    W -->|REST + X-API-Key| A[FastAPI]
    A -->|metadata, results| P[(PostgreSQL 16<br/>+ pgvector<br/>+ tsvector)]
    A -->|original files| S[(Disk / S3)]
    A -->|enqueue job| R[(Redis<br/>broker + results)]
    R --> C1[Celery worker<br/>queue: default]
    R --> C2[Celery worker<br/>queue: ocr]
    C1 & C2 --> S
    C1 & C2 --> P
    C1 -->|tool call, JSON schema| L[LLM API]
    C2 --> T[Tesseract / PaddleOCR]
```

## Request flow

1. **Upload** — `POST /api/v1/documents` streams each file through a SHA-256 hasher and size check,
   sniffs the type from magic bytes (extensions are ignored), stores the original (on a
   shared volume, or in S3) and creates a `documents` row plus a `processing_jobs` row. The job is enqueued only
   after the transaction commits, so a worker never picks up a job it can't see. One bad file in
   a batch is rejected individually; the rest go through.

2. **Ingest** (`documents.process`)
   - *PDF*: ruled tables on digital pages are extracted with pdfplumber and used as a fallback
     for line items when the text parser finds none; page count is read, then pages are split into batches of `PAGE_BATCH_SIZE` (25).
     Each batch is a separate `documents.ocr_pages` task on the `ocr` queue, joined by a Celery
     chord. Per page, the text layer is used if it has enough characters; otherwise the page is
     OCR'd. Full-page scans are decoded at their native resolution rather than re-rendered.
   - *OCR reading order*: side-by-side blocks (Seller | Client) are read column by column, not
     straight across, so the two parties' names and addresses don't interleave. Label/value rows
     and tables are left alone.
   - *Images*: every frame (multi-page TIFF included) is denoised, flattened if the paper is uneven (shadows, stains),
     deskewed and OCR'd.
   - *Spreadsheets*: every sheet is parsed with pandas; title rows above the header are skipped,
     delimiters and encodings are sniffed for CSV.
   - Progress (`pages_done / pages_total`) is updated with an atomic `UPDATE … SET n = n + k`,
     so parallel batches don't overwrite each other.

3. **Extract** (`documents.finalize`)
   - Long PDFs are **segmented** into individual invoices (new invoice number in the header, or
     "page 1 of N").
   - Spreadsheets with recognisable columns are mapped deterministically (no LLM needed);
     rows are grouped by invoice number so line-item layouts work too.
   - Everything else goes to the LLM with a forced tool call whose JSON schema has a
     `value / confidence / evidence` triple per field. Segments are extracted concurrently.
   - **Grounding**: every value must be traceable to the source text (its evidence snippet or the
     value itself). Ungrounded values keep their value but their confidence is capped at 0.3,
     which routes them to review. This is the main guard against hallucinated values.

4. **Validate** — deterministic rules in `pipeline/validation/rules.py` (Decimal arithmetic,
   cent-level tolerance), plus duplicate detection against the database. Any error,
   low-confidence field, ambiguous numeric date (e.g. 03/04/2025), low OCR confidence, a missing currency, or a
   supplier/customer that looks like an address or the merged names of both parties sets
   `needs_review`.

5. **Index** — page text is chunked and embedded (local bge-small via fastembed, 384-d) into
   `chunks.embedding` (HNSW index). Keyword search uses a generated `tsvector` column with a GIN
   index. Indexing failures are logged but don't fail the document.

## Failure handling

| Failure | Behaviour |
|---|---|
| Unsupported / empty file | Rejected at upload with a reason, other files continue |
| Corrupted / password-protected file | Job and document marked `failed` with the error; `POST /jobs/reprocess-failed` retries |
| One unreadable PDF page | Page stored as empty, rest of the document continues |
| LLM rate limit / timeout | SDK retries 3× with backoff, then the task retries 3× (15 s, 30 s, 60 s), then fails |
| Worker crash mid-task | `acks_late` + `reject_on_worker_lost` → task is redelivered; page writes are idempotent |
| Sibling OCR batch already failed | Remaining batches exit early instead of doing wasted work |
| Embedding model unavailable | Logged; keyword search still works |

## Scaling

- API is stateless; run more replicas behind a load balancer (move the rate limiter to Redis).
- OCR is the bottleneck (~1 page/s per process on a scanned page). Scale with
  `WORKER_REPLICAS` × `WORKER_CONCURRENCY`; a 1000-page scanned PDF is split into 40 tasks, so
  8 worker processes bring it from ~17 min to ~2 min. Digital PDFs run at ~560 pages/s.
- The `ocr` queue can be given dedicated, CPU-heavy workers while `default` handles LLM-bound
  finalisation on cheaper ones.
- LLM calls run 4-way concurrent per document; tune `_LLM_CONCURRENCY` against your rate limit.

## Security

- The browser never sees an API key: the Next.js route handler proxies `/api/backend/*` and adds
  `X-API-Key` server-side. Keys are compared in constant time.
- File type is decided by content. Storage keys are generated (`sha[:2]/uuid/sanitised-name`) and
  local paths are checked against traversal. Decompression-bomb limit on images.
- Upload size limit enforced while streaming (no full read into memory).
- Downloads are served with `X-Content-Type-Options: nosniff`.
- Postgres and Redis are only bound to localhost / the compose network.
- Every manual correction is written to `corrections` with old value, new value and author.
