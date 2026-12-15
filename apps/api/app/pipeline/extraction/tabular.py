"""Deterministic extraction for spreadsheets with recognisable column headers.

A sheet can hold one row per invoice, or one row per line item with invoice-level columns
repeated. Both are handled by grouping rows on the invoice-number column.
"""

import re

import pandas as pd

from app.pipeline.types import Sheet
from app.schemas.extraction import ExtractedInvoice, ExtractedLineItem

_SYNONYMS: dict[str, tuple[str, ...]] = {
    "invoice_number": ("invoice number", "invoice no", "invoice #", "inv no", "invoice id", "invoice"),
    "invoice_date": ("invoice date", "date", "issue date", "bill date"),
    "supplier_name": ("supplier", "supplier name", "vendor", "vendor name", "seller"),
    "customer_name": ("customer", "customer name", "client", "buyer", "bill to"),
    "subtotal": ("subtotal", "sub total", "net amount", "net"),
    "tax": ("tax", "vat", "gst", "tax amount", "vat amount"),
    "total": ("total", "invoice total", "grand total", "total amount", "amount due", "gross"),
    "currency": ("currency", "ccy", "curr"),
    "description": ("description", "item", "product", "service", "item description"),
    "quantity": ("quantity", "qty", "units"),
    "unit_price": ("unit price", "price", "rate", "unit cost"),
    "amount": ("amount", "line total", "line amount", "extended"),
}  # fmt: skip
_EXCLUDE = {
    "invoice_date": ("due", "paid", "ship"),
    "invoice_number": ("date",),
    "total": ("sub",),
    "amount": ("tax",),
}
_HEADER_FIELDS = (
    "invoice_number", "invoice_date", "supplier_name", "customer_name",
    "subtotal", "tax", "total", "currency",
)  # fmt: skip
_LINE_FIELDS = ("description", "quantity", "unit_price", "amount")
CONFIDENCE = 0.95


def map_columns(columns: list[str]) -> dict[str, str]:
    """Map our field names to the sheet's column names. Exact synonym matches win over partial."""
    normalised = {col: re.sub(r"[^a-z# ]", " ", str(col).lower()).split() for col in columns}
    normalised = {col: " ".join(words) for col, words in normalised.items()}
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for exact in (True, False):
        for field, names in _SYNONYMS.items():
            if field in mapping:
                continue
            for col, norm in normalised.items():
                if col in used:
                    continue
                hit = norm in names if exact else any(n in norm for n in names if len(n) > 3)
                if hit and not any(word in norm for word in _EXCLUDE.get(field, ())):
                    mapping[field] = col
                    used.add(col)
                    break
    return mapping


def extract_from_sheet(sheet: Sheet, page_number: int) -> list[ExtractedInvoice] | None:
    """Return invoices if the sheet is tabular invoice data, otherwise None (caller falls back to LLM)."""
    mapping = map_columns(list(sheet.frame.columns))
    if "invoice_number" not in mapping or not ({"total", "amount"} & mapping.keys()):
        return None

    frame = sheet.frame.copy()
    key_col = mapping["invoice_number"]
    frame[key_col] = frame[key_col].ffill()  # merged cells / blank repeats in line-item layouts
    frame = frame[frame[key_col].notna()]

    invoices = []
    for number, rows in frame.groupby(key_col, sort=False):
        first_row = int(rows.index[0]) + 2  # +1 header, +1 for 1-based rows
        header = {f: _first(rows, mapping[f]) for f in _HEADER_FIELDS if f in mapping}
        header["invoice_number"] = number

        items = []
        if "description" in mapping or len(rows) > 1:
            for _, row in rows.iterrows():
                values = {f: _clean(row.get(mapping[f])) for f in _LINE_FIELDS if f in mapping}
                if any(v is not None for v in values.values()):
                    items.append(ExtractedLineItem(**values))

        found = [f for f, v in header.items() if v is not None]
        invoices.append(
            ExtractedInvoice(
                **header,
                line_items=items,
                confidence={f: CONFIDENCE for f in found},
                evidence={f: f"{sheet.name}!row {first_row}, column '{mapping[f]}'" for f in found},
                method="tabular",
                page_start=page_number,
                page_end=page_number,
            )
        )
    return invoices or None


def _first(rows: pd.DataFrame, col: str) -> str | None:
    values = rows[col].dropna()
    return _clean(values.iloc[0]) if not values.empty else None


def _clean(value: object) -> str | None:
    if value is None or (isinstance(value, float) and pd.isna(value)) or value is pd.NA:
        return None
    text = str(value).strip()
    return text or None


def line_items_from_tables(tables: list[list[list[str]]]) -> list[ExtractedLineItem]:
    """Line items from ruled tables found in a PDF page (header row + one row per item)."""
    items: list[ExtractedLineItem] = []
    for table in tables:
        header = [str(c).strip() for c in table[0]]
        if len(set(header)) != len(header) or not all(header):
            continue
        mapping = map_columns(header)
        if "total" in mapping and "amount" not in mapping:
            mapping["amount"] = mapping.pop(
                "total"
            )  # a "Total" column in a line table is the line amount
        if "description" not in mapping or not ({"amount", "unit_price"} & mapping.keys()):
            continue
        index = {f: header.index(mapping[f]) for f in _LINE_FIELDS if f in mapping}
        for row in table[1:]:
            values = {f: _clean(row[i]) if i < len(row) else None for f, i in index.items()}
            if values.get("description") and any(values.get(f) for f in ("amount", "unit_price")):
                items.append(ExtractedLineItem(**values))
    return items
