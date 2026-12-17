# DocIntel — AI document intelligence for invoices

Upload invoices as PDFs, scans, photos, Excel or CSV files. DocIntel pulls out structured invoice
data, checks the arithmetic and looks for duplicates, sends anything doubtful to a review queue,
and makes everything searchable through a REST API and a web UI.

```
apps/api        FastAPI + Celery: ingestion, OCR, LLM extraction, validation, search
apps/web        Next.js: upload, progress, review & correction, search, cross-checks
packages/       TypeScript API types generated from the OpenAPI schema
evaluation/     Labelled-dataset evaluation and large-file benchmark (+ reports)
docs/           Architecture, schema, API, design decisions, AI disclosure
infra/          Docker Compose (Postgres+pgvector, Redis, api, worker, web)
scripts/        Sample generator, type generation
```

## Quick start (Docker)

Requirements: Docker with Compose v2.

```bash
cp .env.example .env          # set API_KEYS / WEB_API_KEY (24+ chars, see below); optionally OPENAI_API_KEY
make up                       # or: docker compose -f infra/docker-compose.yml --env-file .env up --build -d
```

- Web UI: http://localhost:3000
- API docs: http://localhost:8000/docs (header `X-API-Key: <one of API_KEYS>`)

**Security.** The stack runs with `ENV=prod`: the API refuses to start with default or short (<24 chars) keys, so
set `API_KEYS` and `WEB_API_KEY` (`openssl rand -hex 24`). The web UI login is enabled by setting
`WEB_PASSWORD_HASH` (`node scripts/hash-password.mjs '<password>'`, single-quote it in `.env`) and
`SESSION_SECRET` (`openssl rand -hex 32`); `WEB_USERNAME` defaults to `admin`. Without a hash the UI is open, so
leave it unset only on a trusted machine. Web and API ports are bound to `127.0.0.1`; put a TLS reverse proxy in
front to expose them. Login is one shared account, and the rate limiter is per API process.

Without an LLM key the system still runs end to end, using the rule-based extractor.
With a key (OpenAI by default, or Anthropic via `LLM_PROVIDER=anthropic`), extraction uses the LLM, and grounding checks run on every value.

To scale OCR: `WORKER_REPLICAS=4 make up`.

Uploaded files are kept on the `uploads` Docker volume, shared by the API and the workers. To run them on
several hosts, use S3 or a compatible store instead: set `STORAGE_BACKEND=s3` and the `S3_*` values in `.env`
(see `.env.example`).

## Local development

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), Node 22, pnpm, `tesseract-ocr`,
PostgreSQL 16 with pgvector, Redis.

```bash
make install                                   # uv sync + pnpm install
docker compose -f infra/docker-compose.yml up -d postgres redis   # or use your own

cd apps/api
export DATABASE_URL=postgresql+psycopg://docintel:docintel@localhost:5432/docintel
uv run alembic upgrade head
uv run uvicorn app.main:app --reload           # API on :8000
uv run celery -A app.worker worker -Q default,ocr -l info   # in another shell

cd ../web && cp .env.example .env.local && pnpm dev        # web on :3000
```

### Running without Docker or Redis

For a quick local test with only Postgres (with `vector` and `pg_trgm`), Tesseract, Python and Node.
Celery runs eagerly, so uploads are processed inside the request and no worker is needed.

```bash
cd apps/api && uv sync --extra dev --extra openai
export DATABASE_URL=postgresql+psycopg://docintel:docintel@localhost:5432/docintel
export CELERY_EAGER=true STORAGE_DIR=/tmp/docintel-uploads
export API_KEYS='["<key>"]'                    # any non-empty key in dev
export LLM_PROVIDER=openai OPENAI_API_KEY=<key> OPENAI_MODEL=gpt-5.6-luna   # or LLM_PROVIDER=heuristic
uv run alembic upgrade head
uv run uvicorn app.main:app --port 8010        # pick any free port

cd ../web && pnpm install && pnpm build
API_URL=http://127.0.0.1:8010 API_KEY=<the same key> pnpm start -p 3010
```

Open http://localhost:3010. To test the login, also set `WEB_USERNAME`, `WEB_PASSWORD_HASH`
(`node scripts/hash-password.mjs '<password>'`) and `SESSION_SECRET` (`openssl rand -hex 32`) for
the web process. `make samples` creates labelled test documents under `evaluation/dataset/`.
Without Postgres installed, `uv pip install pgserver` gives a user-space server (no root needed).

Useful settings (env vars, see `apps/api/app/core/config.py`):

| Variable | Default | |
|---|---|---|
| `LLM_PROVIDER` | `openai` | `openai`, `anthropic` or `heuristic` (rule-based, no API) |
| `OPENAI_API_KEY` | empty | Required for `LLM_PROVIDER=openai` (locally: `uv sync --extra openai`) |
| `OPENAI_MODEL` | `gpt-5.6-luna` | OpenAI model |
| `OPENAI_REASONING_EFFORT` | `none` | Reasoning models that reject tools with reasoning on Chat Completions need `none` |
| `LLM_MODEL` | `claude-sonnet-5-5` | Only used when `LLM_PROVIDER=anthropic` |
| `OCR_REVIEW_CONFIDENCE` | `0.9` | Scans whose worst page OCR confidence is below this are flagged for review (`0` disables) |
| `OCR_ENGINE` | `tesseract` | `paddle` after `uv sync --extra paddle` |
| `PAGE_BATCH_SIZE` | `25` | pages per OCR task |
| `EMBEDDINGS_ENABLED` | `true` | local bge-small embeddings for semantic search |
| `REVIEW_CONFIDENCE_THRESHOLD` | `0.6` | below this, a field is flagged |
| `MAX_UPLOAD_MB` | `200` | Per file. The web UI also caps one upload (all files together) at 1 GB, `middlewareClientMaxBodySize` in `apps/web/next.config.ts` |
| `STORAGE_BACKEND` | `local` | `local` (files under `STORAGE_DIR`) or `s3` |
| `STORAGE_DIR` | `./data/uploads` | Used by `local`; Docker Compose sets `/data` (the `uploads` volume) |
| `S3_ENDPOINT`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY` | bucket `documents` | Used by `s3`; leave the endpoint unset for AWS |

## Tests

```bash
make test-api     # pytest with coverage; integration tests need Postgres (TEST_DATABASE_URL)
make test-web     # typecheck + eslint + vitest
```

The backend suite covers file detection, PDF/OCR/spreadsheet ingestion, the LLM extractor (with
a fake client), the heuristic and tabular extractors, segmentation, validation rules,
reconciliation, every API endpoint, and failure cases (corrupted, empty and password-protected
files, LLM outages, broken pages). Latest local run: **146 passed, 0 skipped, 92% line coverage**
(with Postgres + pgvector and Tesseract available; tests skip if either is missing), plus 13 frontend tests. See `evaluation/reports/test_results.txt`.

## Evaluation

```bash
make samples      # 60 labelled documents across all formats
make eval         # writes evaluation/reports/<extractor>.md/json
cd apps/api && uv run python ../../evaluation/benchmark_large.py   # 1000-page benchmark
```

Accuracy on invoices we did not generate (public dataset, needs network):

```bash
python evaluation/fetch_public_invoices.py evaluation/public_invoices --count 40
cd apps/api && uv run python ../../evaluation/run_public_eval.py ../../evaluation/public_invoices
```

Worn, dirty copies of those invoices (simulated) come from
`python evaluation/degrade_invoices.py evaluation/public_invoices evaluation/public_invoices_noisy`;
score its `worn/` folder with `run_public_eval.py <folder> <tag>`.

Measured results and their limits are in
[`evaluation/reports/evaluation_report.md`](evaluation/reports/evaluation_report.md).

## Documentation

- [Architecture](docs/architecture.md): components, request flow, failure handling, scaling, security
- [Database schema](docs/database-schema.md)
- [API reference](docs/api.md)
- [Design decisions](docs/design-decisions.md): why FastAPI/Celery/pgvector, how hallucination is controlled, known limitations
- [AI prompts & AI-assisted development](docs/ai-disclosure.md)
