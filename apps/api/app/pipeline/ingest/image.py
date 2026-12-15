import io
from collections.abc import Iterator

import numpy as np
from PIL import Image, ImageOps, ImageSequence, UnidentifiedImageError

from app.core.errors import CorruptedFile
from app.db.models.enums import PageMethod
from app.pipeline.ocr import OcrEngine
from app.pipeline.types import PageText

Image.MAX_IMAGE_PIXELS = (
    200_000_000  # allow large scans but still guard against decompression bombs
)


def iter_frames(data: bytes) -> Iterator[np.ndarray]:
    try:
        img = Image.open(io.BytesIO(data))
        img.verify()  # cheap integrity check; the image must be reopened afterwards
        img = Image.open(io.BytesIO(data))
        for frame in ImageSequence.Iterator(img):
            frame = ImageOps.exif_transpose(frame).convert("L")
            yield np.asarray(frame)
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise CorruptedFile(f"Cannot decode image: {exc}") from exc


def extract_image(data: bytes, ocr: OcrEngine) -> list[PageText]:
    pages = []
    for number, frame in enumerate(iter_frames(data), start=1):
        result = ocr.recognize(frame)
        pages.append(PageText(number, result.text, PageMethod.OCR, result.confidence))
    if not pages:
        raise CorruptedFile("Image contains no frames")
    return pages
