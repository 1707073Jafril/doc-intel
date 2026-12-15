"""Parsing helpers for the messy values that come out of OCR and LLMs."""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

_CURRENCY_SYMBOLS = {
    "$": "USD",
    "US$": "USD",
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
    "₹": "INR",
    "৳": "BDT",
    "Tk": "BDT",
    "A$": "AUD",
    "C$": "CAD",
}
_ISO_CURRENCIES = {
    "USD", "EUR", "GBP", "JPY", "INR", "BDT", "AUD", "CAD", "CHF", "CNY", "SGD",
    "AED", "SAR", "HKD", "NZD", "SEK", "NOK", "DKK", "MYR", "THB", "PKR", "ZAR",
}  # fmt: skip

_DATE_FORMATS = (
    "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d",
    "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%d-%b-%Y",
    "%d/%m/%y", "%m/%d/%y",
)  # fmt: skip

_LEGAL_SUFFIXES = re.compile(
    r"\b(inc|incorporated|llc|ltd|limited|plc|corp|corporation|co|company|gmbh|ag|sa|pvt|bv)\b\.?"
)


def parse_amount(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int | float):
        return Decimal(str(value))

    text = str(value).strip()
    if not text:
        return None
    negative = (text.startswith("(") and text.endswith(")")) or text.startswith("-")
    digits = re.sub(r"[^\d.,]", "", text)
    if not digits or not any(c.isdigit() for c in digits):
        return None

    # Decide which separator is the decimal point: the last one, if followed by 1-2 digits.
    last_dot, last_comma = digits.rfind("."), digits.rfind(",")
    decimal_sep = None
    if max(last_dot, last_comma) >= 0:
        sep_pos = max(last_dot, last_comma)
        if 0 < len(digits) - sep_pos - 1 <= 2:
            decimal_sep = digits[sep_pos]
    if decimal_sep:
        thousands = "," if decimal_sep == "." else "."
        digits = digits.replace(thousands, "").replace(decimal_sep, ".")
    else:
        digits = digits.replace(",", "").replace(".", "")

    try:
        amount = Decimal(digits)
    except InvalidOperation:
        return None
    return -amount if negative else amount


def parse_date(value: object, today: date | None = None) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", str(value).strip())
    text = re.sub(r"\s+", " ", text).replace(" ,", ",")
    for fmt in _DATE_FORMATS:
        try:
            parsed = datetime.strptime(text, fmt).date()
        except ValueError:
            continue
        if 1990 <= parsed.year <= (today or date.today()).year + 1:
            return parsed
    return None


def parse_currency(value: object, context: str = "") -> str | None:
    if value:
        code = str(value).strip().upper()
        if code in _ISO_CURRENCIES:
            return code
        if str(value).strip() in _CURRENCY_SYMBOLS:
            return _CURRENCY_SYMBOLS[str(value).strip()]
    if context:
        codes = re.findall(r"\b([A-Z]{3})\b", context)
        for code in codes:
            if code in _ISO_CURRENCIES:
                return code
        for symbol in sorted(_CURRENCY_SYMBOLS, key=len, reverse=True):
            if symbol in context:
                return _CURRENCY_SYMBOLS[symbol]
    return None


def invoice_number_key(value: str | None) -> str | None:
    if not value:
        return None
    key = re.sub(r"[^a-z0-9]", "", value.lower())
    key = re.sub(r"^(invoice|inv|no)+", "", key) or key
    return key or None


def supplier_key(value: str | None) -> str | None:
    if not value:
        return None
    key = _LEGAL_SUFFIXES.sub("", value.lower())
    key = re.sub(r"[^a-z0-9]+", " ", key).strip()
    return key or None


def compact(text: str) -> str:
    """Lowercase alphanumerics only — used to check that a value really appears in the source."""
    return re.sub(r"[^a-z0-9]", "", text.lower())
