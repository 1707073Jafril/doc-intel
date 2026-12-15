# Database schema

![Entity relationship diagram](database-schema.svg)

PostgreSQL 16 with the `vector` extension. Migrations live in `apps/api/migrations`
(`alembic upgrade head`). Enums are stored as `VARCHAR` with a check on the app side, so adding a
status doesn't need a type migration.

```mermaid
erDiagram
    documents ||--o{ pages : has
    documents ||--o{ invoices : contains
    documents ||--o{ processing_jobs : "processed by"
    documents ||--o{ validation_issues : "document-level"
    documents ||--o{ chunks : "indexed as"
    documents |o--o| documents : "duplicate_of"
    invoices ||--o{ line_items : has
    invoices ||--o{ validation_issues : flagged
    invoices ||--o{ corrections : "audit trail"

    documents {
        uuid id PK
        varchar filename
        varchar kind "pdf | image | spreadsheet"
        varchar content_type
        bigint size_bytes
        varchar sha256 "indexed"
        varchar storage_key
        varchar status "queued | processing | completed | needs_review | failed"
        int page_count
        text error
        uuid duplicate_of_id FK
        timestamptz processed_at
    }
    pages {
        uuid id PK
        uuid document_id FK
        int page_number "unique per document"
        text text
        varchar method "digital | ocr | spreadsheet"
        float ocr_confidence
        tsvector search_vector "generated, GIN index"
    }
    invoices {
        uuid id PK
        uuid document_id FK
        int page_start
        int page_end
        varchar invoice_number
        date invoice_date
        varchar supplier_name
        varchar customer_name
        numeric subtotal "14,2"
        numeric tax "14,2"
        numeric total "14,2"
        char currency "ISO 4217"
        varchar invoice_number_key "normalised, dup index"
        varchar supplier_key "normalised, dup index"
        jsonb confidence "field -> 0..1"
        jsonb evidence "field -> source snippet"
        varchar extraction_method "llm:model | tabular | heuristic"
        bool needs_review
        bool reviewed
        jsonb raw
    }
    line_items {
        uuid id PK
        uuid invoice_id FK
        int position
        text description
        numeric quantity "14,4"
        numeric unit_price "14,4"
        numeric amount "14,2"
    }
    validation_issues {
        uuid id PK
        uuid document_id FK
        uuid invoice_id FK "null = document-level"
        varchar code
        varchar severity "error | warning"
        varchar field
        text message
    }
    processing_jobs {
        uuid id PK
        uuid document_id FK
        int attempt
        varchar status "queued | running | succeeded | failed"
        varchar stage "ingest | extract | validate | index | done"
        int pages_total
        int pages_done
        text error
        timestamptz started_at
        timestamptz finished_at
        jsonb timings_ms "stage -> ms"
    }
    corrections {
        uuid id PK
        uuid invoice_id FK
        varchar field
        text old_value
        text new_value
        varchar corrected_by
        timestamptz created_at
    }
    chunks {
        uuid id PK
        uuid document_id FK
        uuid invoice_id FK
        int page_number
        text content
        vector embedding "384-d, HNSW cosine"
    }
```

## Design notes

- **Money is `NUMERIC`, never float.** Validation runs on `Decimal` too.
- **`confidence` and `evidence` are JSONB** next to the values rather than a row per field: they are
  always read with the invoice, and the reviewer UI needs both together.
- **Normalised keys** (`invoice_number_key`, `supplier_key`) strip punctuation, case and legal
  suffixes ("Ltd", "GmbH"…) so `INV-2024/0042` from Acme Ltd matches `inv 2024 0042` from ACME.
  A composite index on both backs duplicate detection and cross-document matching.
- **Processing history** is one `processing_jobs` row per attempt, so retries don't erase what
  happened before. Per-stage timings feed the evaluation and the UI.
- **Search**: `pages.search_vector` is a generated column, so it can never drift from `text`.
  Semantic search runs over `chunks` (≈1000-char windows with overlap) rather than whole pages.
- Everything below `documents` cascades on delete.
