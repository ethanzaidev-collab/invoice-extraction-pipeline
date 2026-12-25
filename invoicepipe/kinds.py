"""What kind of document a page says it is, and where a file starts a new one.

An inbox for invoices also gets statements, reminders, quotes and delivery notes, and scans of
several invoices in one file. The extractor says which kind it takes a document for. This
module looks at the headings by itself, and the two have to agree before anything passes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from statistics import median

from invoicepipe.words import Document, Word

BOOKABLE = ("invoice", "credit_note")
OTHERS = {
    "statement": "a statement of account", "reminder": "a payment reminder", "quote": "a quote", "order_confirmation": "an order confirmation",
    "delivery_note": "a delivery note", "other": "some other document",
}
KINDS = (*BOOKABLE, *OTHERS)
NAMED = {"invoice": "an invoice", "credit_note": "a credit note", **OTHERS}
TITLES: dict[str, tuple[str, ...]] = {
    "invoice": ("invoice", "tax invoice", "vat invoice", "sales invoice", "rechnung"),
    "credit_note": ("credit note", "credit memo", "vat credit note", "credit", "gutschrift"),
    "statement": ("statement", "statement of account", "account statement", "customer statement", "kontoauszug", "saldenbestätigung"),
    "reminder": ("reminder", "payment reminder", "final notice", "overdue notice", "past due notice", "mahnung", "zahlungserinnerung"),
    "quote": ("quote", "quotation", "estimate", "pro forma invoice", "proforma invoice", "pro-forma invoice", "angebot", "kostenvoranschlag", "proformarechnung"),
    "order_confirmation": ("order confirmation", "sales order", "order acknowledgement", "order acknowledgment", "auftragsbestätigung"),
    "delivery_note": ("delivery note", "packing slip", "packing list", "despatch note", "dispatch note", "lieferschein"),
}
LARGE = 1.3  # a heading is this much taller than the usual word


@dataclass
class Heading:
    kind: str
    text: str
    page: int
    words: list[int]


def headings(doc: Document) -> list[Heading]:
    """Titles in large type, such as "Statement of account", with or without a number behind them."""
    if not doc.words:
        return []
    usual = median(w.height for w in doc.words)
    ratio = {p.number: p.height / p.width for p in doc.pages}
    out: list[Heading] = []
    cell: list[Word] = []

    def close() -> None:
        if cell and min(w.height for w in cell) >= LARGE * usual:
            text = re.sub(r"\s+(no\.?|nr\.?|#|number)?\s*[A-Z0-9./#-]*\d[A-Z0-9./-]*$", "", " ".join(w.text for w in cell), flags=re.IGNORECASE).strip(" :.").casefold()
            kind = next((k for k, titles in TITLES.items() if text in titles), None)
            if kind:
                out.append(Heading(kind, " ".join(w.text for w in cell), cell[0].page, [w.id for w in cell]))
        cell.clear()

    for word in doc.words:
        if cell and (word.line != cell[-1].line or word.x0 - cell[-1].x1 > 1.1 * word.height * ratio.get(word.page, 1.35)):
            close()
        cell.append(word)
    close()
    return out


def starts(value: object, pages: int) -> list[int]:
    """The pages on which a document starts, from an extractor's answer. Anything odd means one document."""
    if not isinstance(value, list) or not all(type(x) is int for x in value):
        return [1]
    clean = sorted(set(value))
    return clean if clean and clean[0] == 1 and clean[-1] <= pages else [1]
