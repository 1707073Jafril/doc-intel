from dataclasses import dataclass
from typing import Protocol

import numpy as np


@dataclass(slots=True)
class OcrResult:
    text: str
    confidence: float  # 0..1, mean over recognised words


class OcrEngine(Protocol):
    name: str

    def recognize(self, image: np.ndarray) -> OcrResult: ...
