# Design decisions

The brief suggests Node/NestJS, BullMQ and a separate vector database. I kept the spirit of each
suggestion but changed three things. Here's why.

## Python backend instead of NestJS

OCR, PDF parsing, pandas/openpyxl and the LLM SDK are all native Python. With a NestJS API I
would still need a Python service for the pipeline, which means two codebases, an RPC boundary
and duplicated models. FastAPI gives the same things NestJS would (typed request/response
models, OpenAPI, dependency injection) with one language end to end. The OpenAPI schema is
turned into TypeScript types for the frontend, so the contract is still shared.

## Celery + Redis instead of BullMQ

Same pattern (Redis-backed queue, retries, acknowledgements), Python-native. Chords let a
1000-page PDF fan out into page batches and join for extraction. Separate `default` and `ocr`
queues let CPU-heavy OCR workers scale independently.

## pgvector instead of a separate vector database

Semantic search has to be filtered by invoice fields (supplier, date range, amount). With the
vectors in Postgres that's one SQL query with a `WHERE` clause; with a separate vector database
it's two systems to keep in sync and a join in application code. HNSW in pgvector is fast enough
well into the millions of chunks. Keyword search uses Postgres full-text search (`tsvector` +
GIN), and hybrid mode merges the two with reciprocal rank fusion, which needs no score tuning.

## Extraction: LLM, but checked

- **Forced tool call with a JSON schema** rather than "reply in JSON": the response always parses.
- **Value + confidence + evidence per field.** The evidence must be copied from the document.
- **Grounding check after the call.** If neither the evidence snippet nor the value can be found
  in the source text, confidence is capped at 0.3 → the field goes to review. The value is kept so
  the reviewer can see what the model proposed.
- **Nulls are first-class.** The prompt tells the model not to compute missing values (e.g. tax
  from a rate) and the schema allows null everywhere. The evaluation measures this separately
  ("missing-value accuracy").
- **Arithmetic is never the LLM's job.** All checks are deterministic `Decimal` code.
- **Spreadsheets skip the LLM** when headers map to known fields: faster, free, and exact.
- **Providers.** Anthropic and OpenAI (Chat Completions, forced `record_invoice` function call) sit
  behind the same client interface (`LLM_PROVIDER`). The grounding check and validation are
  provider-independent.
- **Heuristic fallback.** Without an API key the system still runs end to end using a
  label-based extractor. It's also the offline baseline in the evaluation.

## OCR: Tesseract by default, PaddleOCR optional

Tesseract installs as a single apt package and is predictable on CPU. PaddleOCR is better on
low-quality phone photos but adds ~500 MB, so it's an optional extra (`OCR_ENGINE=paddle`).
Both sit behind the same `OcrEngine` interface.

Measured on 150 synthetic documents (60 noisy scans): with the rule-based extractor Tesseract
scored 91–97% and Paddle 72–82% (Paddle drops spaces, which breaks the label regexes); with the
LLM extractor Paddle was slightly ahead (95.6% vs 93.9%, mostly on PNGs). Paddle also needs
~500 MB and ~36 s to start. Tesseract stays the default; Paddle is worth trying with the LLM path.

One finding from the evaluation: binarising images ourselves (adaptive or Otsu threshold) before
Tesseract **reduced** field accuracy on noisy scans by 5–15 points compared with passing a
deskewed grayscale image and letting Tesseract binarise internally. The preprocessing now stops
at grayscale → upscale → median blur → deskew. Page segmentation mode 6 also beat 3 and 4.

Dirty, old scans need three more steps, each applied only when the page needs it (applying them
always cost accuracy on clean scans): flatten uneven paper tone (shadows, stains), an extra denoise
before upscaling when the page is speckled, and a projection-profile skew estimate that speckle
can't fool. On simulated old invoices this took rule-based accuracy from 22.5% to 94.3% at the mild
level; see the evaluation report for the limits.

For scanned PDFs the embedded page image is decoded at native resolution instead of
re-rendering the page at 300 dpi: 5.6× faster on the evaluation set and slightly more accurate.

## Smaller choices

- **Sync SQLAlchemy.** Celery tasks are synchronous anyway; FastAPI runs sync endpoints in a
  threadpool. One session model everywhere is simpler than mixing async and sync.
- **Enums as VARCHAR** (`native_enum=False`): adding a status doesn't need an `ALTER TYPE`.
- **Content-addressed storage keys** and SHA-256 on upload: identical re-uploads are linked to
  the original (`duplicate_of_id`) but still processed, because the user may want a fresh run.
- **Same-origin proxy in Next.js** instead of CORS + a public key in the browser bundle.
- **No repository layer.** Queries live in `services/` next to the logic that uses them; a
  repository abstraction over SQLAlchemy would mostly be pass-through methods.

## Known limitations

- The segmenter relies on invoice numbers in page headers. Invoices without a number that span
  several pages may be merged with a neighbour. An LLM page classifier would fix this at extra cost.
- The rate limiter is in-process. With several API replicas it needs to move to Redis.
- Semantic search embeds page text only, not the structured fields.
- PaddleOCR integration targets the 2.x API and isn't covered by CI.
