from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

WEAK_API_KEYS = {"dev-key", "change-me", "changeme", "secret", "test"}
MIN_PROD_KEY_LENGTH = 24


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    api_keys: list[str] = Field(default_factory=lambda: ["dev-key"])
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    rate_limit_per_minute: int = 120

    database_url: str = "postgresql+psycopg://docintel:docintel@localhost:5432/docintel"
    redis_url: str = "redis://localhost:6379/0"
    celery_eager: bool = False

    storage_backend: Literal["local", "s3"] = "local"
    storage_dir: Path = Path("./data/uploads")
    s3_endpoint: str | None = None
    s3_bucket: str = "documents"
    s3_access_key: str | None = None
    s3_secret_key: str | None = None

    max_upload_mb: int = 200
    max_files_per_request: int = 50

    ocr_engine: Literal["tesseract", "paddle"] = "tesseract"
    ocr_dpi: int = 300
    ocr_lang: str = "eng"
    ocr_psm: int = 6
    # Pages with fewer extracted characters than this are treated as scanned.
    min_text_chars_per_page: int = 40
    page_batch_size: int = 25

    llm_provider: Literal["anthropic", "openai", "heuristic"] = "openai"
    anthropic_api_key: str | None = None
    openai_api_key: str | None = None
    openai_model: str | None = "gpt-5.6-luna"
    openai_reasoning_effort: str | None = "none"
    llm_model: str = "claude-sonnet-5-5"
    llm_timeout_s: float = 60.0
    llm_max_input_chars: int = 60_000

    embeddings_enabled: bool = True
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384

    review_confidence_threshold: float = 0.6
    # Invoices on pages OCR'd below this mean word confidence go to review (0 disables).
    ocr_review_confidence: float = 0.9
    amount_tolerance: str = "0.02"

    @model_validator(mode="after")
    def _reject_weak_keys_in_prod(self) -> "Settings":
        if self.env == "prod":
            bad = [
                k
                for k in self.api_keys
                if k.lower() in WEAK_API_KEYS or len(k) < MIN_PROD_KEY_LENGTH
            ]
            if bad or not self.api_keys:
                raise ValueError(
                    f"API_KEYS must hold keys of at least {MIN_PROD_KEY_LENGTH} characters "
                    "and no well-known defaults when ENV=prod"
                )
        return self

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def use_llm(self) -> bool:
        if self.llm_provider == "anthropic":
            return bool(self.anthropic_api_key)
        if self.llm_provider == "openai":
            return bool(self.openai_api_key and self.openai_model)
        return False


@lru_cache
def get_settings() -> Settings:
    return Settings()
