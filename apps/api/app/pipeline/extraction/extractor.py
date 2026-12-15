import logging
import re
from functools import lru_cache
from typing import Any

from app.core.config import Settings, get_settings
from app.pipeline.extraction.heuristic import extract_heuristic
from app.pipeline.extraction.llm_client import AnthropicClient, LlmClient, OpenAIClient
from app.pipeline.normalize import compact, parse_amount
from app.schemas.extraction import SCALAR_FIELDS, ExtractedInvoice

log = logging.getLogger(__name__)

# Values the model claims but that can't be found in the source text get capped at this.
UNGROUNDED_CONFIDENCE = 0.3
# Fields whose value should appear verbatim in the document even without evidence.
_TEXT_FIELDS = {"invoice_number", "supplier_name", "customer_name"}
_AMOUNT_FIELDS = {"subtotal", "tax", "total"}
_NUMBER_RE = re.compile(r"\d[\d.,]*\d|\d")


class InvoiceExtractor:
    def __init__(self, llm: LlmClient | None, max_input_chars: int = 60_000):
        self.llm = llm
        self.max_input_chars = max_input_chars

    @property
    def method(self) -> str:
        return f"llm:{self.llm.model}" if self.llm else "heuristic"

    def extract(self, text: str) -> ExtractedInvoice:
        if not text.strip():
            return ExtractedInvoice(method=self.method)
        if self.llm is None:
            return extract_heuristic(text)

        raw = self.llm.extract(truncate(text, self.max_input_chars))
        invoice = from_tool_output(raw, method=self.method)
        return ground(invoice, text)


def from_tool_output(raw: dict[str, Any], method: str) -> ExtractedInvoice:
    values: dict[str, Any] = {}
    confidence: dict[str, float] = {}
    evidence: dict[str, str] = {}
    for name in SCALAR_FIELDS:
        field = raw.get(name) or {}
        if not isinstance(field, dict):
            field = {"value": field, "confidence": 0.5, "evidence": None}
        values[name] = field.get("value")
        if field.get("value") is not None:
            confidence[name] = float(field.get("confidence") or 0)
            if field.get("evidence"):
                evidence[name] = str(field["evidence"])[:300]

    invoice = ExtractedInvoice(
        **values,
        line_items=raw.get("line_items") or [],
        confidence=confidence,
        evidence=evidence,
        method=method,
    )
    # Drop confidence/evidence for anything that failed to parse (e.g. "N/A" as a total).
    for name in list(invoice.confidence):
        if getattr(invoice, name) is None:
            invoice.confidence.pop(name)
            invoice.evidence.pop(name, None)
    return invoice


def ground(invoice: ExtractedInvoice, source: str) -> ExtractedInvoice:
    """Cap confidence for values that can't be traced back to the source text."""
    haystack = compact(source)
    amounts = {a for token in _NUMBER_RE.findall(source) if (a := parse_amount(token)) is not None}
    for name in list(invoice.confidence):
        value = getattr(invoice, name)
        snippet = invoice.evidence.get(name)
        if snippet and compact(snippet) in haystack:
            continue
        if name in _AMOUNT_FIELDS and value in amounts:
            continue
        if name in _TEXT_FIELDS and value and compact(str(value)) in haystack:
            continue
        invoice.confidence[name] = min(invoice.confidence[name], UNGROUNDED_CONFIDENCE)
    return invoice


def truncate(text: str, limit: int) -> str:
    """Keep the head (parties, numbers) and the tail (totals) when a document is too long."""
    if len(text) <= limit:
        return text
    head = int(limit * 0.7)
    tail = limit - head
    return f"{text[:head]}\n\n[... {len(text) - limit} characters omitted ...]\n\n{text[-tail:]}"


def build_extractor(settings: Settings | None = None) -> InvoiceExtractor:
    settings = settings or get_settings()
    llm: LlmClient | None = None
    if settings.use_llm:
        llm = (
            OpenAIClient(settings)
            if settings.llm_provider == "openai"
            else AnthropicClient(settings)
        )
    if llm is None:
        log.info("No LLM configured; using heuristic extraction")
    return InvoiceExtractor(llm, settings.llm_max_input_chars)


@lru_cache
def get_extractor() -> InvoiceExtractor:
    return build_extractor()
