"""Wraps the Ollama chat API with JSON-schema-constrained structured output."""

from __future__ import annotations

import logging

import ollama

from eco_loop.agent.decision import ControlDecision
from eco_loop.config import LLMSettings

logger = logging.getLogger(__name__)

# `is_fallback` is our own bookkeeping field, not something the LLM should
# be asked to produce - strip it from the schema we constrain generation to.
_LLM_OUTPUT_SCHEMA = ControlDecision.model_json_schema()
_LLM_OUTPUT_SCHEMA["properties"].pop("is_fallback", None)
if "is_fallback" in _LLM_OUTPUT_SCHEMA.get("required", []):
    _LLM_OUTPUT_SCHEMA["required"].remove("is_fallback")


class LLMClient:
    def __init__(self, settings: LLMSettings) -> None:
        self._settings = settings
        self._client = ollama.Client(host=settings.base_url, timeout=settings.request_timeout_seconds)

    def decide(self, messages: list[dict[str, str]]) -> ControlDecision:
        response = self._client.chat(
            model=self._settings.model,
            messages=messages,
            format=_LLM_OUTPUT_SCHEMA,
            options={"temperature": 0.2},
        )
        content = response.message.content
        if not content:
            raise ValueError("LLM returned empty response content")
        return ControlDecision.model_validate_json(content)
