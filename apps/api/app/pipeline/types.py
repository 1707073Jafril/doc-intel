from dataclasses import dataclass, field

import pandas as pd

from app.db.models.enums import FileKind, PageMethod


@dataclass(frozen=True, slots=True)
class DetectedFile:
    kind: FileKind
    fmt: str  # pdf, png, jpeg, tiff, xlsx, xls, csv
    content_type: str


@dataclass(slots=True)
class PageText:
    page_number: int
    text: str
    method: PageMethod
    ocr_confidence: float | None = None
    tables: list[list[list[str]]] = field(default_factory=list)  # ruled tables, digital pages only


@dataclass(slots=True)
class Sheet:
    name: str
    frame: pd.DataFrame


@dataclass(slots=True)
class IngestResult:
    pages: list[PageText]
    sheets: list[Sheet] = field(default_factory=list)
    page_count: int = 0
