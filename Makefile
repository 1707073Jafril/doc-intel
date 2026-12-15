COMPOSE = docker compose -f infra/docker-compose.yml --env-file .env
API = cd apps/api &&

.PHONY: help up down logs dev install test test-api test-web lint migrate types samples eval

help:            ## Show this help
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

up:              ## Build and start the full stack
	@test -f .env || cp .env.example .env
	$(COMPOSE) up --build -d
	@echo "Web: http://localhost:3000   API docs: http://localhost:8000/docs"

down:            ## Stop the stack
	$(COMPOSE) down

logs:            ## Tail api + worker logs
	$(COMPOSE) logs -f api worker

dev:             ## Start the stack with hot reload
	$(COMPOSE) -f infra/docker-compose.dev.yml up --build

install:         ## Install local dev dependencies
	$(API) uv sync --extra dev
	pnpm install

test: test-api test-web  ## Run all tests

test-api:        ## Backend tests (integration tests need Postgres; see README)
	$(API) uv run pytest --cov=app --cov-report=term-missing

test-web:        ## Frontend typecheck, lint and unit tests
	pnpm --filter web typecheck && pnpm --filter web lint && pnpm --filter web test

lint:            ## Lint everything
	$(API) uv run ruff check app tests && uv run ruff format --check app tests
	pnpm --filter web lint

migrate:         ## Apply database migrations
	$(API) uv run alembic upgrade head

types:           ## Regenerate frontend API types from the OpenAPI schema
	bash scripts/gen-api-types.sh

samples:         ## Generate the labelled evaluation dataset
	$(API) uv run python ../../scripts/generate_samples.py --out ../../evaluation/dataset

eval:            ## Run the evaluation and write evaluation/reports/
	$(API) uv run python ../../evaluation/run_eval.py --dataset ../../evaluation/dataset
