"""The offline stand-in for a language model: label rules for the bundled layouts.

It knows the wording and the table shapes of layouts L01 to L10 and nothing else. It exists
so that the demo, the tests and CI run without a key. On a layout it was not written for it
finds some fields and misses others, and the checks then send the invoice to a person.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from invoicepipe import values as v
from invoicepipe.accounts import find_accounts
from invoicepipe.extract import Extracted
from invoicepipe.kinds import OTHERS, headings
from invoicepipe.words import Document, Word

SUFFIX = {"inc.", "inc", "ltd", "ltd.", "llc", "gmbh", "co.", "ag"}
LABELS: dict[str, tuple[str, ...]] = {
    "invoice_number": (
        "invoice number", "memo number", "invoice no.", "credit note no.", "credit no.", "rechnungsnummer:", "gutschriftnummer:", "document no.",
        "invoice #", "credit note #", "number", "tax invoice", "taxinvoice", "credit note", "invoice",
    ),
    "issue_date": ("date of invoice", "invoice date", "document date", "rechnungsdatum:", "datum:", "tax point", "issued", "dated", "date"),
    "due_date": ("payment due", "payable by", "due date", "zahlbar bis:", "pay before", "due"),
    "vendor_tax_id": ("federal tax id", "gst reg. no.", "gst reg no:", "vat registration", "vat reg.", "vat no.", "ust-idnr.", "tax id:", "taxid:", "tax id", "ein"),
}
TOTALS: dict[str, tuple[str, ...]] = {
    "subtotal": ("subtotal", "subtotal:", "sub-total", "merchandise", "net total", "goods total", "zwischensumme", "sum of goods"),
    "discount": ("discount", "less discount", "trade discount", "rabatt", "discount of", "contract discount", "promo discount", "less"),
    "shipping": ("freight", "shipping", "carriage", "delivery", "versandkosten", "postage", "fuel surcharge", "crating and freight", "shipping & handling:", "delivery charge"),
    "total": ("total", "amount due", "total due", "invoice total", "gesamtbetrag", "to pay", "total payable", "balance due", "order total:", "grand total"),
    "tax_total": ("total vat",),
}
TAX = ("sales tax", "tax", "vat", "mwst.", "vat at", "gst", "add gst")
COLUMNS: dict[str, tuple[str, ...]] = {
    "n": ("#", "pos.", "no", "sku"),
    "description": ("description", "item", "product", "goods", "beschreibung", "service", "item description"),
    "quantity": ("qty", "quantity", "menge", "units"),
    "unit_price": ("unit price", "price", "unit", "each", "einzelpreis", "rate", "rate (s$)", "u/price"),
    "tax_rate": ("vat",),
    "amount": ("amount", "total", "net", "line total", "betrag", "amount (s$)", "extended", "ext. price"),
}
DATE = re.compile(r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}[ -][^\W\d]+\.?[ -]\d{2,4}|[^\W\d]+ \d{1,2}, ?\d{4}")


@dataclass
class Line:
    words: list[Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    def cells(self, gap: float = 1.1) -> list[list[Word]]:
        """Groups of words separated by more than a word space."""
        out: list[list[Word]] = []
        for word in self.words:
            if out and word.x0 - out[-1][-1].x1 < gap * word.height * _ratio(word):
                out[-1].append(word)
            else:
                out.append([word])
        return out


_page_ratio: dict[int, float] = {}


def _ratio(word: Word) -> float:
    """Page height over page width, to compare a gap across the page with a height down it."""
    return _page_ratio.get(word.page, 1.35)


def _text(words: list[Word]) -> str:
    return " ".join(w.text for w in words)


def _fold(words: list[Word]) -> str:
    return _text(words).casefold()


def _item(words: list[Word] | None, value: str | None = None) -> dict[str, Any] | None:
    return {"value": value if value is not None else _text(words), "words": [w.id for w in words]} if words else None


class OfflineExtractor:
    name = "offline rules"
    offline = True

    def __init__(self, buyer_name: str):
        self.buyer = buyer_name.casefold()

    def extract(self, doc: Document) -> Extracted:
        _page_ratio.clear()
        _page_ratio.update({p.number: p.height / p.width for p in doc.pages})
        rows: dict[int, list[Word]] = {}
        for word in doc.words:
            rows.setdefault(word.line, []).append(word)
        lines = [Line(row) for row in rows.values()]
        other = next((h.kind for h in headings(doc) if h.page == 0 and h.kind in OTHERS), None)
        if other:
            return Extracted({"doc_type": other, "starts": [1], "fields": {"vendor_name": self._vendor(lines)}, "lines": [], "taxes": []})
        starts = self._starts(doc, lines)
        if len(starts) > 1:
            lines = [line for line in lines if line.words[0].page < starts[1] - 1]
            doc = Document(doc.pages, [w for line in lines for w in line.words])
        fields: dict[str, Any] = {"vendor_name": self._vendor(lines), "bank_account": self._account(doc), "po_number": self._order(doc)}
        table_end, items, left = self._table(lines)
        for name in ("invoice_number", "issue_date", "due_date", "vendor_tax_id"):
            fields[name] = self._labelled(name, lines)
        credit = any(re.match(r"(credit( note| memo)?|vat credit note|gutschrift)\b", _fold(cell)) for line in lines[:14] for cell in line.cells())
        totals, taxes = self._totals([Line([w for w in line.words if w.x0 > left - 0.02]) for line in lines[table_end:]])
        fields.update(totals)
        fields["currency"] = self._currency(doc)
        if fields.get("tax_total") is None and len(taxes) == 1:
            fields["tax_total"] = taxes[0]["amount"]
        return Extracted({"doc_type": "credit_note" if credit else "invoice", "starts": starts, "fields": {k: x for k, x in fields.items() if x}, "lines": items, "taxes": taxes})

    def _starts(self, doc: Document, lines: list[Line]) -> list[int]:
        """A page that names a number of its own near the top starts a new document."""
        top = lambda page: [x for x in lines if x.words[0].page == page and x.words[0].y0 < 0.45]
        out, last = [1], self._labelled("invoice_number", top(0))
        for page in range(1, len(doc.pages)):
            number = self._labelled("invoice_number", top(page))
            if number and last and number["value"] != last["value"]:
                out.append(page + 1)
                last = number
        return out

    def _vendor(self, lines: list[Line]) -> dict | None:
        found: list[tuple[float, list[Word]]] = []
        for line in lines[:16]:
            for cell in line.cells():
                for end, word in enumerate(cell):
                    if word.text.casefold().rstrip(",") in SUFFIX and end >= 1:
                        if end + 1 < len(cell) and cell[end + 1].text.casefold().rstrip(",") in SUFFIX:
                            continue
                        name = cell[: end + 1]
                        if self.buyer not in _fold(name).rstrip(",") and not _fold(name).startswith(("to:", "for", "bill")):
                            found.append((max(w.height for w in name), name))
                        break
        if not found:
            return None
        _, name = max(found, key=lambda x: x[0])
        return _item(name, _text(name).rstrip(","))

    def _account(self, doc: Document) -> dict | None:
        found = find_accounts(doc)
        return _item(*found[0]) if found else None

    def _order(self, doc: Document) -> dict | None:
        for word in doc.words:
            if re.fullmatch(r"PO-\d{4,6}[,.]?", word.text):
                return _item([word], word.text.rstrip(",."))
        return None

    def _currency(self, doc: Document) -> dict | None:
        signs = [w for w in doc.words if v.parse_currency(w.text) and not re.search(r"[a-z]{3}", w.text)]
        sure = [w for w in signs if re.search(r"SGD|S\$|£|€", w.text)]
        chosen = (sure or signs)[:1]
        return _item(chosen, v.parse_currency(chosen[0].text)) if chosen else None

    def _labelled(self, name: str, lines: list[Line]) -> dict | None:
        for label in LABELS[name]:
            size = len(label.split())
            for index, line in enumerate(lines[:40]):
                for start in range(len(line.words) - size + 1):
                    if _fold(line.words[start : start + size]) != label:
                        continue
                    after = line.words[start + size :]
                    found = self._value(name, after[:6]) if after else None
                    if found is None and index + 1 < len(lines):
                        head = line.words[start]
                        for below in lines[index + 1 : index + 3]:
                            under = [w for w in below.words if w.page == head.page and w.x1 > head.x0 - 0.01 and w.x0 < head.x0 + 0.21]
                            found = self._value(name, under[:6], tight=True)
                            if found or under:
                                break
                    if found:
                        return found
        return None

    def _value(self, name: str, words: list[Word], tight: bool = False) -> dict | None:
        if not words:
            return None
        if name in ("issue_date", "due_date"):
            for size in (3, 2, 1):
                part = words[:size]
                text = _text(part).rstrip(",;")
                if len(part) == size and DATE.fullmatch(text):
                    return _item(part, text)
            return None
        first = words[0]
        text = first.text.strip(",;")
        if name == "vendor_tax_id":
            return _item([first], text) if re.fullmatch(r"[A-Z0-9-]{8,14}", text) and re.search(r"\d", text) else None
        # Copies are sometimes retyped with spaces: "WT 04321" for "WT-04321".
        part = [first]
        for word in words[1:4]:
            if word.x0 - part[-1].x1 > 0.7 * word.height * _ratio(word) or not re.fullmatch(r"[A-Z]{0,4}\d*,?", word.text) or part[-1].text.endswith(","):
                break
            part.append(word)
        text = _text(part).strip(",;")
        return _item(part, text) if re.fullmatch(r"[A-Z0-9][A-Z0-9 /.-]{3,22}", text) and re.search(r"\d{3}", text) else None

    def _table(self, lines: list[Line]) -> tuple[int, list[dict[str, Any]], float]:
        """Item rows, read with the column order of the table's own header.

        Also returns the table's left edge: what stands further left belongs to a side column.
        """
        left = 0.0
        order: list[str] = []
        items: list[dict[str, Any]] = []
        end = 0
        for index, line in enumerate(lines):
            header = self._header(line)
            if header:
                (order, edge), end = header, index + 1
                left = edge if edge > 0.2 else 0.0
                continue
            line = Line([w for w in line.words if w.x0 > left - 0.02])
            if not order or not line.words:
                continue
            row = self._row(line, order)
            if row:
                items.append(row)
                end = index + 1
            elif self._total_label(line) and items:
                break
        return end, items, left

    def _header(self, line: Line) -> tuple[list[str], float] | None:
        for start in range(max(len(line.words) - 3, 0)):
            if order := self._columns(line.words[start:]):
                return order, line.words[start].x0
        return None

    @staticmethod
    def _columns(words: list[Word]) -> list[str] | None:
        order: list[str] = []
        index = 0
        while index < len(words):
            for size in (2, 1):
                part = words[index : index + size]
                name = next((c for c, labels in COLUMNS.items() if len(part) == size and _fold(part) in labels), None)
                if name:
                    order.append(name)
                    index += size
                    break
            else:
                return None
        return order if {"description", "quantity", "unit_price", "amount"} <= set(order) and len(set(order)) == len(order) else None

    def _row(self, line: Line, order: list[str]) -> dict[str, Any] | None:
        place = order.index("description")
        left, right = order[:place], order[place + 1 :]
        words = line.words
        if len(words) < len(order):
            return None
        tail = words[len(words) - len(right) :]
        head = words[: len(left)]
        middle = words[len(left) : len(words) - len(right)]
        out: dict[str, Any] = {}
        for name, word in [*zip(left, head, strict=True), *zip(right, tail, strict=True)]:
            if name == "n":
                continue
            reader = {"quantity": v.parse_quantity, "unit_price": v.parse_money, "amount": v.parse_money, "tax_rate": v.parse_rate}[name]
            if reader(word.text) is None:
                return None
            out[name] = _item([word])
        out["description"] = _item(middle)
        return out if middle else None

    def _total_label(self, line: Line) -> str | None:
        text = line.text.casefold()
        for name, labels in TOTALS.items():
            if any(text.startswith(label) for label in labels):
                return name
        return "tax" if text.startswith(TAX) else None

    def _totals(self, lines: list[Line]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        fields: dict[str, Any] = {}
        taxes: list[dict[str, Any]] = []
        for line in lines:
            words = line.words
            amounts = self._amounts(words)
            if not amounts:
                continue
            # A tax table row on the left of the totals: "20% £100.00 £20.00".
            if len(amounts) >= 2 and v.parse_rate(words[0].text) is not None and amounts[0][0] == 1:
                taxes.append({"rate": _item([words[0]]), "base": _item(amounts[0][1]), "amount": _item(amounts[1][1])})
                words = words[amounts[1][0] + len(amounts[1][1]) :]
                amounts = self._amounts(words)
                if not amounts:
                    continue
            place, amount = amounts[-1]
            name = _fold(words[:place])
            if name.startswith("vat rate"):
                name = re.sub(r"^vat rate net vat ", "", name)
            plain = re.sub(r"\s*\(?\d+(?:[.,]\d+)?\s?%\)?:?", "", name).strip()
            for field, labels in TOTALS.items():
                if plain in labels and field not in fields:
                    fields[field] = _item(amount)
                    break
            else:
                rate = next((words[i : i + size] for size in (1, 2) for i in range(place - size + 1) if v.parse_rate(_text(words[i : i + size])) is not None), None)
                if rate and plain.startswith(TAX):
                    base = amounts[0][1] if len(amounts) > 1 else None
                    taxes.append({"rate": _item(rate), "base": _item(base), "amount": _item(amount)})
        return fields, [{k: x for k, x in t.items() if x} for t in taxes]

    @staticmethod
    def _amounts(words: list[Word]) -> list[tuple[int, list[Word]]]:
        """Every amount on a line with the currency that belongs to it."""
        out: list[tuple[int, list[Word]]] = []
        for index, word in enumerate(words):
            start, end = index, index + 1
            if not re.search(r"[.,]\d{2}\)?$", word.text):
                continue
            if index and re.fullmatch(r"-?(?:SGD|USD|EUR|GBP|[$£€])", words[index - 1].text):
                start -= 1
            if end < len(words) and words[end].text in ("€", "EUR"):
                end += 1
            if v.parse_money(_text(words[start:end])) is not None:
                out.append((start, words[start:end]))
        return out
