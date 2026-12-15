import json
from typing import Any, Protocol

from app.core.config import Settings
from app.pipeline.extraction.prompts import INVOICE_TOOL, SYSTEM_PROMPT, USER_TEMPLATE


class LlmError(Exception):
    """Raised for failures worth retrying at the task level (rate limits, timeouts, 5xx)."""


class LlmClient(Protocol):
    model: str

    def extract(self, text: str) -> dict[str, Any]: ...


class AnthropicClient:
    def __init__(self, settings: Settings):
        import anthropic

        self._anthropic = anthropic
        self.model = settings.llm_model
        self._client = anthropic.Anthropic(
            api_key=settings.anthropic_api_key,
            timeout=settings.llm_timeout_s,
            max_retries=3,  # SDK handles backoff for 429/5xx
        )

    def extract(self, text: str) -> dict[str, Any]:
        try:
            response = self._client.messages.create(
                model=self.model,
                max_tokens=4096,
                temperature=0,
                system=SYSTEM_PROMPT,
                tools=[INVOICE_TOOL],
                tool_choice={"type": "tool", "name": INVOICE_TOOL["name"]},
                messages=[{"role": "user", "content": USER_TEMPLATE.format(text=text)}],
            )
        except (self._anthropic.APIConnectionError, self._anthropic.APIStatusError) as exc:
            raise LlmError(str(exc)) from exc

        for block in response.content:
            if block.type == "tool_use":
                return dict(block.input)
        raise LlmError("Model did not return a tool call")


class OpenAIClient:
    """Same forced-tool-call contract as AnthropicClient, via OpenAI Chat Completions."""

    def __init__(self, settings: Settings):
        import openai

        self._openai = openai
        self.model = settings.openai_model or ""
        self._reasoning_effort = settings.openai_reasoning_effort
        self._client = openai.OpenAI(
            api_key=settings.openai_api_key,
            timeout=settings.llm_timeout_s,
            max_retries=3,
        )

    def extract(self, text: str) -> dict[str, Any]:
        name = INVOICE_TOOL["name"]
        tool = {
            "type": "function",
            "function": {
                "name": name,
                "description": INVOICE_TOOL["description"],
                "parameters": INVOICE_TOOL["input_schema"],
            },
        }
        extra = {"reasoning_effort": self._reasoning_effort} if self._reasoning_effort else {}
        try:
            response = self._client.chat.completions.create(
                **extra,
                model=self.model,
                temperature=0,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": USER_TEMPLATE.format(text=text)},
                ],
                tools=[tool],
                tool_choice={"type": "function", "function": {"name": name}},
            )
        except (self._openai.APIConnectionError, self._openai.APIStatusError) as exc:
            raise LlmError(str(exc)) from exc

        calls = response.choices[0].message.tool_calls if response.choices else None
        if not calls:
            raise LlmError("Model did not return a tool call")
        try:
            args = json.loads(calls[0].function.arguments)
        except (json.JSONDecodeError, TypeError) as exc:
            raise LlmError("Model returned malformed tool arguments") from exc
        if not isinstance(args, dict):
            raise LlmError("Model returned malformed tool arguments")
        return args
