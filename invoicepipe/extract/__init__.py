"""Extractors. Each takes a document and answers in the same form: word numbers and values."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Protocol

from invoicepipe.config import Settings
from invoicepipe.words import Document


@dataclass
class Extracted:
    answer: Any  # whatever came back; ground.py decides what of it is true
    masked: frozenset[int] = frozenset()  # words the extractor saw only as asterisks
    usage: dict[str, Any] = field(default_factory=dict)
    parts: list[tuple[str, bytes]] | None = None  # a file with several documents, taken apart: the pages in words, and the new file
    by: str | None = None  # who found the values, when it was not the extractor that is set up


class ExtractorError(Exception):
    """The extractor could not answer. The message is shown to the user, so it holds no internals."""


class Extractor(Protocol):
    name: str  # shown in the app and stored with every extraction
    offline: bool

    def extract(self, doc: Document) -> Extracted: ...


def choose_provider() -> str:
    """LLM_PROVIDER if it is set, else the provider whose key is there, else the offline rules. A ChatGPT plan is somebody's own, so it is never picked unasked."""
    provider = (os.environ.get("LLM_PROVIDER") or "").strip().lower()
    if provider:
        if provider not in ("anthropic", "openai", "chatgpt", "offline"):
            raise SystemExit(f"LLM_PROVIDER is {provider!r}. Use anthropic, openai, chatgpt or offline.")
        return provider
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic"
    return "openai" if os.environ.get("OPENAI_API_KEY") else "offline"


def get_extractor(settings: Settings) -> Extractor:
    provider = choose_provider()
    if provider == "offline":
        from invoicepipe.extract.offline import OfflineExtractor

        return OfflineExtractor(settings.buyer_name)
    from invoicepipe.extract.llm import AnthropicExtractor, ChatGPTPlanExtractor, OpenAIExtractor

    return {"anthropic": AnthropicExtractor, "openai": OpenAIExtractor, "chatgpt": ChatGPTPlanExtractor}[provider](settings)
