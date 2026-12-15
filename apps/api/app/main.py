from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import documents, health, invoices, jobs, search
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import setup_logging
from app.core.security import rate_limit, require_api_key


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(json_output=settings.env == "prod")

    app = FastAPI(
        title="Document Intelligence API",
        version="0.1.0",
        description="Upload invoices and financial documents; get validated, searchable data back.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["X-API-Key", "Content-Type"],
    )
    register_error_handlers(app)

    protected = [Depends(require_api_key), Depends(rate_limit)]
    for module in (documents, invoices, jobs, search):
        app.include_router(module.router, prefix="/api/v1", dependencies=protected)
    app.include_router(health.stats_router, prefix="/api/v1", dependencies=protected)
    app.include_router(health.router)
    return app


app = create_app()
