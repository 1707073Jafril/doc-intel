"""Split a long PDF into individual invoices.

Large batches usually arrive as one scanned PDF with many invoices back to back. A page starts
a new invoice when it shows an invoice header with a different invoice number, or says
"page 1 of N". Pages without either signal belong to the current invoice.
"""

import re
from dataclasses import dataclass

from app.pipeline.normalize import invoice_number_key
from app.pipeline.types import PageText

_INVOICE_HEADER = re.compile(r"\b(tax\s+)?invoice\b", re.I)
_INVOICE_NO = re.compile(
    r"\binv(?:oice)?\.?\s*(?:no\.?|number|num|#|id)\s*[:#.]?\s*([A-Z0-9][A-Z0-9\-/_.]{2,30})", re.I
)
_PAGE_ONE = re.compile(r"\bpage\s+1\s*(of|/)\s*\d+", re.I)
_MAX_PAGES_PER_INVOICE = 20


@dataclass(slots=True)
class Segment:
    pages: list[PageText]

    @property
    def start(self) -> int:
        return self.pages[0].page_number

    @property
    def end(self) -> int:
        return self.pages[-1].page_number

    @property
    def text(self) -> str:
        return "\n\n".join(f"--- page {p.page_number} ---\n{p.text}" for p in self.pages)


def segment_pages(pages: list[PageText]) -> list[Segment]:
    segments: list[Segment] = []
    current_key: str | None = None

    for page in sorted(pages, key=lambda p: p.page_number):
        key = _invoice_key(page.text)
        starts_new = (
            not segments
            or _PAGE_ONE.search(page.text) is not None
            or (key is not None and key != current_key)
            or len(segments[-1].pages) >= _MAX_PAGES_PER_INVOICE
        )
        if starts_new:
            segments.append(Segment([page]))
            current_key = key
        else:
            segments[-1].pages.append(page)
            current_key = current_key or key

    return [s for s in segments if any(p.text.strip() for p in s.pages)]


def _invoice_key(text: str) -> str | None:
    head = text[:1500]  # invoice numbers live in the header block
    if not _INVOICE_HEADER.search(head):
        return None
    match = _INVOICE_NO.search(head)
    if not match or not any(c.isdigit() for c in match.group(1)):
        return None
    return invoice_number_key(match.group(1))
