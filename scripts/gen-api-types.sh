#!/usr/bin/env bash
# Regenerate the frontend's API types from the FastAPI OpenAPI schema.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"

cd "$root/apps/api"
uv run python -c "import json; from app.main import app; print(json.dumps(app.openapi(), indent=2))" \
  > "$root/packages/api-types/openapi.json"

cd "$root"
pnpm --filter @docintel/api-types generate
echo "API types updated: packages/api-types/src/schema.ts"
