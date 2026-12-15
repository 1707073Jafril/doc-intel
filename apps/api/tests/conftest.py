import os
import shutil
import tempfile

# Settings are read at import time, so configure the test environment first.
_tmp = tempfile.mkdtemp(prefix="docintel-test-")
os.environ.update(
    {
        "ENV": "test",
        "CELERY_EAGER": "true",
        "LLM_PROVIDER": "heuristic",
        "EMBEDDINGS_ENABLED": "false",
        "STORAGE_BACKEND": "local",
        "STORAGE_DIR": _tmp,
        "API_KEYS": '["test-key"]',
        "PAGE_BATCH_SIZE": "2",
        "RATE_LIMIT_PER_MINUTE": "10000",
    }
)
os.environ.setdefault(
    "DATABASE_URL",
    os.environ.get(
        "TEST_DATABASE_URL", "postgresql+psycopg://docintel:docintel@localhost:5432/docintel_test"
    ),
)

import pytest  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.pipeline.extraction.extractor import InvoiceExtractor  # noqa: E402
from tests.factories import InvoiceSpec  # noqa: E402

HAS_TESSERACT = shutil.which("tesseract") is not None
_db_state: dict[str, bool] = {}


def pytest_collection_modifyitems(config, items):
    skip_ocr = pytest.mark.skip(reason="tesseract binary not installed")
    for item in items:
        if "ocr" in item.keywords and not HAS_TESSERACT:
            item.add_marker(skip_ocr)


@pytest.fixture
def spec() -> InvoiceSpec:
    return InvoiceSpec()


@pytest.fixture
def heuristic() -> InvoiceExtractor:
    return InvoiceExtractor(llm=None)


# --- database-backed fixtures ------------------------------------------------------------------


def _prepare_schema(engine) -> bool:
    """Create the schema. Returns whether pgvector is available.

    Without pgvector the embedding column falls back to a float array so everything except
    semantic search can still be tested against a plain PostgreSQL.
    """
    from sqlalchemy import Float
    from sqlalchemy.dialects.postgresql import ARRAY

    from app.db.base import Base
    from app.db.models import Chunk

    with engine.begin() as conn:
        try:
            with conn.begin_nested():
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            has_vector = True
        except Exception:
            has_vector = False

    if not has_vector:
        table = Chunk.__table__
        table.c.embedding.type = ARRAY(Float)
        table.indexes = {ix for ix in table.indexes if ix.name != "ix_chunks_embedding"}

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    return has_vector


@pytest.fixture(scope="session")
def db_engine():
    engine = create_engine(get_settings().database_url)
    try:
        with engine.connect():
            pass
    except OperationalError:
        pytest.skip("PostgreSQL not reachable (set TEST_DATABASE_URL)")
    _db_state["pgvector"] = _prepare_schema(engine)

    from app.db.session import reset_engine

    reset_engine(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def db(db_engine):
    from app.db.base import Base
    from app.db.session import session_factory

    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with db_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} CASCADE"))
    session = session_factory()()
    yield session
    session.close()


@pytest.fixture
def client(db):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app, headers={"X-API-Key": "test-key"}) as c:
        yield c


@pytest.fixture
def requires_pgvector(db_engine):
    if not _db_state.get("pgvector"):
        pytest.skip("pgvector extension not installed")
