import numpy as np

from app.pipeline.ocr.base import OcrResult
from app.pipeline.ocr.preprocess import to_gray, upscale_if_small

_LINE_TOLERANCE = 0.6  # fraction of box height within which two boxes count as one line


class PaddleEngine:
    """PaddleOCR 2.x. Installed via the `paddle` extra; heavier but better on noisy scans."""

    name = "paddle"

    def __init__(self, lang: str = "en"):
        from paddleocr import PaddleOCR  # imported lazily: ~2s and several hundred MB

        self._ocr = PaddleOCR(use_angle_cls=True, lang=lang, show_log=False)

    def recognize(self, image: np.ndarray) -> OcrResult:
        gray = upscale_if_small(to_gray(image))
        result = self._ocr.ocr(np.stack([gray] * 3, axis=-1), cls=True)
        boxes = result[0] if result and result[0] else []
        if not boxes:
            return OcrResult(text="", confidence=0.0)

        items = []
        for box, (text, conf) in boxes:
            ys = [p[1] for p in box]
            items.append((min(ys), max(ys) - min(ys), min(p[0] for p in box), text, conf))
        items.sort(key=lambda i: (i[0], i[2]))

        lines: list[list[tuple]] = []
        for item in items:
            if lines and abs(item[0] - lines[-1][0][0]) < lines[-1][0][1] * _LINE_TOLERANCE:
                lines[-1].append(item)
            else:
                lines.append([item])

        text = "\n".join(" ".join(i[3] for i in sorted(line, key=lambda i: i[2])) for line in lines)
        confidence = sum(i[4] for i in items) / len(items)
        return OcrResult(text=text, confidence=round(float(confidence), 3))
