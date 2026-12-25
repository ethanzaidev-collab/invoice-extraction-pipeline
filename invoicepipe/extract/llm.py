"""Language models behind the extractor interface.

A request holds the system prompt and the numbered words, nothing else: no file, no picture,
no name of the uploaded file, nothing about earlier invoices or the vendor file.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

from invoicepipe.config import Settings
from invoicepipe.extract import Extracted, ExtractorError
from invoicepipe.extract.prompt import MOST_WORDS, SCHEMA, render, system_prompt, words_to_mask
from invoicepipe.words import Document

TIMEOUT = 180.0
MOST_TOKENS = 32_000  # long invoices need room, and a model's own thinking counts too


class _Model:
    offline = False
    provider = ""
    key_name = ""
    default_model = ""

    def __init__(self, settings: Settings, http_client: Any = None):
        self.model = settings.llm_model or self.default_model
        self.effort = settings.llm_effort
        self.masks = settings.masks
        self.system = system_prompt(settings.buyer_name)
        self.name = f"{self.model} ({self.provider})"
        if not os.environ.get(self.key_name):
            raise SystemExit(f"LLM_PROVIDER asks for {self.provider}, but {self.key_name} is not set. Put it into .env.")
        self.client = self._connect(http_client)

    def _connect(self, http_client: Any) -> Any:
        raise NotImplementedError

    def _ask(self, user: str) -> tuple[str, dict[str, Any]]:
        raise NotImplementedError

    def extract(self, doc: Document) -> Extracted:
        if len(doc.words) > MOST_WORDS:
            raise ExtractorError(f"The document has {len(doc.words):,} words. The limit for the language model is {MOST_WORDS:,}.")
        masked = words_to_mask(doc, self.masks)
        started = time.monotonic()
        text, usage = self._ask(render(doc, masked))
        try:
            answer = json.loads(text)
        except json.JSONDecodeError as error:
            raise ExtractorError("The language model's answer could not be read.") from error
        return Extracted(answer, masked, {"model": self.model, **usage, "seconds": round(time.monotonic() - started, 1)})

    def _explain(self, error: Exception, sdk: Any) -> ExtractorError:
        """A sentence for the user. The provider's own message may quote the request, so it stays out."""
        if isinstance(error, sdk.AuthenticationError | sdk.PermissionDeniedError):
            return ExtractorError(f"{self.provider} refused the API key. Check {self.key_name}.")
        if isinstance(error, sdk.RateLimitError):
            return ExtractorError(f"{self.provider} is limiting requests at the moment. Try again later.")
        if isinstance(error, sdk.NotFoundError):
            return ExtractorError(f"{self.provider} does not know the model {self.model}. Check LLM_MODEL.")
        if isinstance(error, sdk.APITimeoutError):
            return ExtractorError(f"{self.provider} did not answer in time. Try again.")
        if isinstance(error, sdk.APIConnectionError):
            return ExtractorError(f"{self.provider} could not be reached. Check the connection and try again.")
        return ExtractorError(f"{self.provider} answered with an error. Try again.")


class AnthropicExtractor(_Model):
    provider = "Anthropic"
    key_name = "ANTHROPIC_API_KEY"
    default_model = "claude-sonnet-5-6"

    def _connect(self, http_client: Any) -> Any:
        import anthropic

        return anthropic.Anthropic(timeout=TIMEOUT, max_retries=2, http_client=http_client)

    def _ask(self, user: str) -> tuple[str, dict[str, Any]]:
        import anthropic

        output: dict[str, Any] = {"format": {"type": "json_schema", "schema": SCHEMA}}
        if self.effort:
            output["effort"] = self.effort
        try:
            # Streamed, because a long answer may take longer than a plain request is allowed to.
            with self.client.messages.stream(model=self.model, max_tokens=MOST_TOKENS, system=self.system, messages=[{"role": "user", "content": user}], output_config=output) as stream:
                message = stream.get_final_message()
        except anthropic.AnthropicError as error:
            raise self._explain(error, anthropic) from error
        if message.stop_reason == "refusal":
            raise ExtractorError("The language model declined to read this document.")
        if message.stop_reason != "end_turn":
            raise ExtractorError("The language model did not finish its answer.")
        text = "".join(block.text for block in message.content if block.type == "text")
        return text, {"input_tokens": message.usage.input_tokens, "output_tokens": message.usage.output_tokens}


class OpenAIExtractor(_Model):
    provider = "OpenAI"
    key_name = "OPENAI_API_KEY"
    default_model = "gpt-6.2-sol"

    def _connect(self, http_client: Any) -> Any:
        import openai

        return openai.OpenAI(timeout=TIMEOUT, max_retries=2, http_client=http_client)

    def _ask(self, user: str) -> tuple[str, dict[str, Any]]:
        import openai

        options: dict[str, Any] = {"reasoning": {"effort": self.effort}} if self.effort else {}
        try:
            response = self.client.responses.create(
                model=self.model, instructions=self.system, input=user, max_output_tokens=MOST_TOKENS, store=False,
                text={"format": {"type": "json_schema", "name": "invoice", "schema": SCHEMA, "strict": True}}, **options)
        except openai.OpenAIError as error:
            raise self._explain(error, openai) from error
        parts = [part for item in response.output if item.type == "message" for part in item.content]
        if any(part.type == "refusal" for part in parts):
            raise ExtractorError("The language model declined to read this document.")
        if response.status != "completed":
            raise ExtractorError("The language model did not finish its answer.")
        usage = response.usage
        return "".join(part.text for part in parts if part.type == "output_text"), {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens} if usage else {}
