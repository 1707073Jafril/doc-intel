"""Prompts are versioned so extraction results can be traced back to the prompt that produced them."""

PROMPT_VERSION = "invoice-extract/v3"

SYSTEM_PROMPT = """\
You extract structured data from business invoices. The text you receive came from PDF text \
layers, OCR or spreadsheets, so expect broken lines, OCR typos and columns out of order.

Rules:
- Only report values that are actually present in the document. If a field is not there, set \
its value to null and its confidence to 0. Never calculate, infer or guess a missing value — \
for example do not compute a tax amount from a rate, and do not assume a currency from a country.
- The `evidence` for every non-null value must be a short snippet copied verbatim from the \
document text that shows where the value came from.
- `confidence` is your probability (0 to 1) that the value is correct. Lower it when OCR noise \
makes a value hard to read, or when several candidates exist.
- Amounts: plain numbers as strings with a dot as decimal separator and no thousands \
separators or currency symbols, e.g. "1234.50". Use a leading minus for credits.
- Dates: ISO format YYYY-MM-DD. If the day/month order is ambiguous, use the order implied by \
the rest of the document and lower confidence.
- Currency: ISO 4217 code (USD, EUR, BDT, ...) only when a code or an unambiguous symbol is shown.
- supplier_name is the party issuing the invoice; customer_name is the party being billed.
- Line items: one entry per billed row. Do not include subtotal, tax, shipping-summary or total \
rows as line items.
- If the text contains more than one invoice, extract only the first one.
"""

USER_TEMPLATE = """\
Extract the invoice fields from the document below by calling the record_invoice tool.

<document>
{text}
</document>"""


def _field(kind: str, description: str) -> dict:
    return {
        "type": "object",
        "description": description,
        "properties": {
            "value": {"type": [kind, "null"]},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "evidence": {"type": ["string", "null"]},
        },
        "required": ["value", "confidence", "evidence"],
    }


INVOICE_TOOL = {
    "name": "record_invoice",
    "description": "Record the fields extracted from one invoice.",
    "input_schema": {
        "type": "object",
        "properties": {
            "invoice_number": _field("string", "Invoice number / ID as printed"),
            "invoice_date": _field("string", "Issue date, YYYY-MM-DD"),
            "supplier_name": _field("string", "Issuing company"),
            "customer_name": _field("string", "Billed company or person"),
            "subtotal": _field("string", "Amount before tax"),
            "tax": _field("string", "Total tax amount (VAT/GST/sales tax)"),
            "total": _field("string", "Final amount due including tax"),
            "currency": _field("string", "ISO 4217 code"),
            "line_items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "description": {"type": ["string", "null"]},
                        "quantity": {"type": ["string", "null"]},
                        "unit_price": {"type": ["string", "null"]},
                        "amount": {"type": ["string", "null"]},
                    },
                    "required": ["description", "quantity", "unit_price", "amount"],
                },
            },
        },
        "required": [
            "invoice_number",
            "invoice_date",
            "supplier_name",
            "customer_name",
            "subtotal",
            "tax",
            "total",
            "currency",
            "line_items",
        ],  # fmt: skip
    },
}
