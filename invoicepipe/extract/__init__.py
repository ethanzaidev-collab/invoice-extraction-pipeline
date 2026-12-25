"""Extractors. Each takes a document and answers in the same form: word numbers and values."""

from __future__ import annotations

from typing import Any, Protocol

from invoicepipe.words import Document


class Extractor(Protocol):
    name: str  # shown in the app and stored with every extraction

    def extract(self, doc: Document) -> dict[str, Any]: ...


def get_extractor(buyer_name: str) -> Extractor:
    from invoicepipe.extract.offline import OfflineExtractor

    return OfflineExtractor(buyer_name)
