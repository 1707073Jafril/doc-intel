from dataclasses import dataclass
from itertools import groupby
from statistics import median

import numpy as np
import pytesseract
from pytesseract import Output

from app.pipeline.ocr.base import OcrResult
from app.pipeline.ocr.preprocess import preprocess

# A gap wider than this many text heights, alone in its line, separates two columns.
_COLUMN_GAP = 5.0


@dataclass(slots=True)
class _Word:
    text: str
    left: int
    right: int
    height: int


def _column_gap(line: list[_Word]) -> tuple[int, int, int] | None:
    """The line's only wide gap as (start x, end x, text height), or None."""
    height = int(median(w.height for w in line))
    gaps = [
        (a.right, b.left, height)
        for a, b in zip(line, line[1:], strict=False)
        if b.left - a.right > _COLUMN_GAP * height
    ]
    return gaps[0] if len(gaps) == 1 else None


def _same_split(a: tuple[int, int, int], b: tuple[int, int, int]) -> bool:
    # The right column must start at about the same x on every line of the run.
    return max(a[0], b[0]) < min(a[1], b[1]) and abs(a[1] - b[1]) <= 2 * max(a[2], b[2])


def _is_label_value(line: list[_Word], gap: tuple[int, int, int]) -> bool:
    left = [w for w in line if w.right <= gap[0]]
    right = [w for w in line if w.left >= gap[1]]
    return bool(left and right) and left[-1].text.endswith(":") and not right[-1].text.endswith(":")


def reading_order(lines: list[list[_Word]]) -> list[str]:
    """Join words into lines, reading side-by-side blocks (seller | client) column by column.

    Tesseract's psm 6 reads straight across, which interleaves two-column address blocks. A run of
    at least two lines sharing one wide gap is emitted as the left column, then the right column.
    """
    out: list[str] = []
    i = 0
    while i < len(lines):
        gap = _column_gap(lines[i])
        j = i + 1
        while gap and j < len(lines) and (g := _column_gap(lines[j])) and _same_split(gap, g):
            j += 1
        if gap and j - i >= 2:
            mid = (gap[0] + gap[1]) / 2
            # "Date of issue:   06/19/2020" is a label and its value, not two columns.
            while i < j and _is_label_value(lines[i], gap):
                out.append(" ".join(w.text for w in lines[i]))
                i += 1
            run = lines[i:j]
            for left_side in (True, False):
                for line in run:
                    part = [w for w in line if ((w.left + w.right) / 2 < mid) == left_side]
                    if part:
                        out.append(" ".join(w.text for w in part))
            i = j
        else:
            out.append(" ".join(w.text for w in lines[i]))
            i += 1
    return out


class TesseractEngine:
    name = "tesseract"

    def __init__(self, lang: str = "eng", psm: int = 6):
        # psm 6 (uniform block) keeps table rows on one line; it beat psm 3/4 on the eval set.
        self.lang = lang
        self.config = f"--oem 1 --psm {psm}"

    def recognize(self, image: np.ndarray) -> OcrResult:
        prepared = preprocess(image)
        data = pytesseract.image_to_data(
            prepared, lang=self.lang, config=self.config, output_type=Output.DICT
        )
        words = [
            (
                (data["block_num"][i], data["par_num"][i], data["line_num"][i]),
                _Word(word, data["left"][i], data["left"][i] + data["width"][i], data["height"][i]),
                float(conf),
            )
            for i, (word, conf) in enumerate(zip(data["text"], data["conf"], strict=True))
            if word.strip() and float(conf) >= 0
        ]
        if not words:
            return OcrResult(text="", confidence=0.0)

        lines = [[w[1] for w in group] for _, group in groupby(words, key=lambda w: w[0])]
        confidence = sum(w[2] for w in words) / len(words) / 100
        return OcrResult(text="\n".join(reading_order(lines)), confidence=round(confidence, 3))
