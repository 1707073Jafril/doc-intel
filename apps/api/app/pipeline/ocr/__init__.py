import logging
from functools import lru_cache

from app.core.config import get_settings
from app.pipeline.ocr.base import OcrEngine, OcrResult
from app.pipeline.ocr.tesseract import TesseractEngine

log = logging.getLogger(__name__)


@lru_cache
def get_ocr_engine() -> OcrEngine:
    settings = get_settings()
    if settings.ocr_engine == "paddle":
        try:
            from app.pipeline.ocr.paddle import PaddleEngine

            return PaddleEngine()
        except ImportError:
            log.warning("paddleocr not installed, falling back to tesseract")
    return TesseractEngine(lang=settings.ocr_lang, psm=settings.ocr_psm)


__all__ = ["OcrEngine", "OcrResult", "get_ocr_engine"]
