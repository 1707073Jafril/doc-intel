"""Rule-based extractor.

Used when no LLM is configured, and as the offline baseline in the evaluation. It only reads
values next to explicit labels, so it misses things but rarely makes them up.
"""

import re

from app.pipeline.normalize import parse_currency, parse_date
from app.schemas.extraction import ExtractedInvoice, ExtractedLineItem

AMOUNT = r"\(?-?[$€£₹৳]?\s?(?:\d{1,3}(?:[,\s]\d{3})+|\d+)[.,]\d{2}\)?"
_AMOUNT_RE = re.compile(AMOUNT)
_INVOICE_NO_RE = re.compile(
    r"\binv(?:oice)?\.?\s*(?:no\.?|number|num|#|id)?\s*[:#.]?\s*([A-Z0-9][A-Z0-9\-/_.]{2,30})",
    re.IGNORECASE,
)
_DATE_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}"
    r"|\d{1,2}(?:st|nd|rd|th)? [A-Za-z]{3,9},? \d{4}"
    r"|[A-Za-z]{3,9} \d{1,2}(?:st|nd|rd|th)?,? \d{4}"
)
_LINE_ITEM_RE = re.compile(
    rf"^(?P<desc>.*?[A-Za-z].*?)\s+(?P<qty>\d+(?:\.\d+)?)\s+(?P<unit>{AMOUNT})\s+(?P<amt>{AMOUNT})\s*$"
)
_SUMMARY_WORDS = re.compile(
    r"\b(sub\s*-?total|total|tax|vat|gst|balance|amount due|discount)\b", re.I
)
_CUSTOMER_LABEL = re.compile(
    r"^\s*(bill(?:ed)?\s+to|sold\s+to|customer|client)\s*[:\-]?\s*(.*)$", re.I
)
_SUPPLIER_LABEL = re.compile(r"^\s*(from|supplier|vendor|seller)\s*[:\-]\s*(.*)$", re.I)
_HEADER_NOISE = re.compile(r"^(tax\s+)?invoice\b|^page\s+\d|^original|^copy\b", re.I)

LABELLED = 0.7
GUESSED = 0.4


def extract_heuristic(text: str) -> ExtractedInvoice:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    fields: dict[str, object] = {}
    confidence: dict[str, float] = {}
    evidence: dict[str, str] = {}

    def put(name: str, value: object, line: str, conf: float) -> None:
        if value is not None and name not in fields:
            fields[name] = value
            confidence[name] = conf
            evidence[name] = line[:200]

    for line in lines:
        if (m := _INVOICE_NO_RE.search(line)) and any(c.isdigit() for c in m.group(1)):
            put("invoice_number", m.group(1).rstrip(".-/"), line, LABELLED)
            break

    for line in lines:
        lowered = line.lower()
        if "date" in lowered and not any(w in lowered for w in ("due", "delivery", "ship")):
            for candidate in _DATE_RE.findall(line):
                if parsed := parse_date(candidate):
                    put("invoice_date", parsed, line, LABELLED)
                    break
        if "invoice_date" in fields:
            break

    _put_amount(lines, r"\bsub\s*-?\s*total\b", "subtotal", put)
    _put_amount(lines, r"\b(tax|vat|gst)\b", "tax", put, exclude=r"sub\s*-?total|incl|before|excl")
    _put_amount(
        lines,
        r"\b(grand\s+total|total\s+due|amount\s+due|balance\s+due|total)\b",
        "total",
        put,
        exclude=r"sub\s*-?\s*total",
        prefer_last=True,
    )

    if re.search(r"net\s+worth", text, re.I) and re.search(r"gross\s+worth", text, re.I):
        # "Total  net  vat  gross" summary row under Net worth / VAT / Gross worth headings.
        for line in lines:
            amounts = _AMOUNT_RE.findall(line)
            if re.match(r"\s*total\b", line, re.I) and len(amounts) == 3:
                for name, amount in zip(("subtotal", "tax", "total"), amounts, strict=True):
                    put(name, amount, line, LABELLED)
                break

    for i, line in enumerate(lines):
        if m := _CUSTOMER_LABEL.match(line):
            value = m.group(2) or (lines[i + 1] if i + 1 < len(lines) else None)
            put("customer_name", value, line, LABELLED)
            break

    for i, line in enumerate(lines):
        if m := _SUPPLIER_LABEL.match(line):
            value = m.group(2) or (lines[i + 1] if i + 1 < len(lines) else None)
            put("supplier_name", value, line, LABELLED)
            break
    else:
        # Fall back to the first line that looks like a name — usually the letterhead.
        for line in lines[:8]:
            if _looks_like_name(line):
                put("supplier_name", line, line, GUESSED)
                break

    if currency := parse_currency(None, context=text):
        # An explicit ISO code is reliable; a bare "$" could be USD, CAD, AUD...
        put("currency", currency, currency, LABELLED if currency in text else GUESSED)

    items = []
    for line in lines:
        if _SUMMARY_WORDS.search(line):
            continue
        if m := _LINE_ITEM_RE.match(line):
            items.append(
                ExtractedLineItem(
                    description=m["desc"], quantity=m["qty"], unit_price=m["unit"], amount=m["amt"]
                )
            )

    return ExtractedInvoice(
        **fields, line_items=items, confidence=confidence, evidence=evidence, method="heuristic"
    )


def _put_amount(lines, label, name, put, exclude=None, prefer_last=False) -> None:
    label_re = re.compile(label, re.I)
    exclude_re = re.compile(exclude, re.I) if exclude else None
    candidates = [
        (line, amounts[-1])
        for line in lines
        if label_re.search(line)
        and not (exclude_re and exclude_re.search(line))
        and (amounts := _AMOUNT_RE.findall(line))
    ]
    if candidates:
        line, amount = candidates[-1] if prefer_last else candidates[0]
        put(name, amount, line, LABELLED)


def _looks_like_name(line: str) -> bool:
    if _HEADER_NOISE.search(line) or _DATE_RE.search(line) or _AMOUNT_RE.search(line):
        return False
    letters = sum(c.isalpha() for c in line)
    return letters >= 3 and letters / len(line) > 0.6 and len(line) <= 80
