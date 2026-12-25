"""An answer without a model, for files that carry their own data.

The data says what each value is. This module looks for each of them on the page and answers
like any other extractor, with word numbers. A value that is not on the page gets none, and
``ground.py`` then calls it unconfirmed, as it would for a model that made something up.
"""

from __future__ import annotations

from typing import Any

from invoicepipe.accounts import find_accounts
from invoicepipe.extract import Extracted
from invoicepipe.ground import FIELDS, LINE_FIELDS, TAX_FIELDS, Hints, canonical
from invoicepipe.orders import key
from invoicepipe.words import Document, Word

NAMES = {"UBL": "e-invoice data (UBL)", "CII": "e-invoice data (CII)"}
# Printed or not, nothing is missing when a page leaves these out.
MAY_BE_ABSENT = {"tax_total", "tax_rate", "base"}
SPAN = {"money": 2, "date": 3, "rate": 2, "id": 3, "quantity": 1, "currency": 1}


def usable(doc: Document) -> bool:
    """Whether the data alone describes the invoice. Some profiles hold only the totals."""
    return bool(doc.einvoice and doc.einvoice.get("lines"))


class _Page:
    def __init__(self, doc: Document):
        self.rows: list[list[Word]] = []
        for word in doc.words:
            if not self.rows or self.rows[-1][0].line != word.line:
                self.rows.append([])
            self.rows[-1].append(word)
        self.accounts = {number: part for part, number in find_accounts(doc)}
        self.known: dict[str, dict[str, list[tuple[int, list[Word]]]]] = {}

    def places(self, kind: str, value: str) -> list[tuple[int, list[Word]]]:
        """Every place where words of this kind say this value: the row and the words."""
        if kind == "account":
            return [(0, self.accounts[value])] if value in self.accounts else []
        if kind not in self.known:
            found: dict[str, list[tuple[int, list[Word]]]] = {}
            for number, row in enumerate(self.rows):
                for start in range(len(row)):
                    for size in range(SPAN[kind], 0, -1):
                        part = row[start : start + size]
                        if len(part) < size:
                            continue
                        text = " ".join(w.text for w in part)
                        readings = {canonical(kind, text, Hints(day_first=d))[0] for d in ((True, False) if kind == "date" else (None,))}
                        for reading in readings - {None}:
                            found.setdefault(key(reading) if kind == "id" else str(reading), []).append((number, part))
            self.known[kind] = found
        places = self.known[kind].get(key(value) if kind == "id" else value, [])
        shortest = min((len(p) for _, p in places), default=0)
        return [(n, p) for n, p in places if len(p) == shortest]

    def text(self, value: str, near: int | None = None) -> list[Word]:
        """The words of a longer text, which may be wrapped onto the next rows. Of several places, the one in the largest type."""
        wanted = key(value)
        order = range(len(self.rows)) if near is None else sorted(range(max(near - 2, 0), min(near + 2, len(self.rows))), key=lambda n: abs(n - near))
        places = []
        for number in order:
            for start in range(len(self.rows[number])):
                found = self._follow(number, start, wanted)
                if found and near is not None:
                    return found
                places += [found] if found else []
        return max(places, key=lambda part: part[0].height, default=[])

    def _follow(self, number: int, start: int, wanted: str) -> list[Word]:
        row, at, out, so_far = self.rows[number], start, [], ""
        left = row[start].x0
        for _ in range(60):
            if at >= len(row) or not wanted.startswith(so_far + key(row[at].text)):
                following = next((n for n in range(number + 1, min(number + 3, len(self.rows))) if any(abs(w.x0 - left) < 0.02 for w in self.rows[n])), None)
                if not out or following is None:
                    return []
                number, row = following, self.rows[following]
                at = next(i for i, w in enumerate(row) if abs(w.x0 - left) < 0.02)
                if not wanted.startswith(so_far + key(row[at].text)) or not key(row[at].text):
                    return []
            so_far += key(row[at].text)
            out.append(row[at])
            at += 1
            if so_far == wanted:
                return out
        return []


def _cite(kind: str, value: str, words: list[Word]) -> dict[str, Any]:
    text = f"{value}%" if kind == "rate" else value
    if kind == "quantity" and len(value.partition(".")[2]) == 3:
        text += "0"  # see einvoice.shown
    return {"value": text, "words": [w.id for w in words]}


def answer(doc: Document) -> dict[str, Any]:
    data = doc.einvoice or {}
    if data.get("places"):  # a page drawn from the data: every place is known
        by_id = doc.by_id()
        find = lambda path, kind, value: [by_id[i] for i in data["places"].get(path, [])]
        return _fill(data, find)
    page = _Page(doc)
    used: set[int] = set()
    rows: dict[int, int] = {}
    after = 0
    for i, line in enumerate(data["lines"]):
        # The row of an item is the first unused one that holds its amount, its price and its quantity.
        best = None
        for number, _ in page.places("money", line["amount"] or ""):
            fits = sum(any(n == number for n, _ in page.places(kind, line[name] or "")) for name, kind in (("unit_price", "money"), ("quantity", "quantity")))
            if number not in used and number >= after and fits == 2:
                best = number
                break
        if best is not None:
            rows[i] = best
            used.add(best)
            after = best

    def find(path: str, kind: str, value: str) -> list[Word]:
        parts = path.split(".")
        if kind == "text":
            return page.text(value, rows.get(int(parts[1])) if parts[0] == "lines" else None)
        places = page.places(kind, value)
        if parts[0] == "lines":
            row = rows.get(int(parts[1]))
            here = [p for n, p in places if n == row]
            if parts[2] == "amount":  # with a quantity of one the price and the amount are the same figure
                return here[-1] if here else []
            return here[0] if here else []
        if path in ("subtotal", "discount", "shipping", "tax_total", "total") or parts[0] == "taxes":
            places = [(n, p) for n, p in places if n > after] or places
        if not places:
            return []
        return places[-1 if path == "total" else 0][1]

    return _fill(data, find)


def _fill(data: dict[str, Any], find: Any) -> dict[str, Any]:
    def cited(path: str, kind: str, value: str | None) -> dict[str, Any] | None:
        if value is None:
            return None
        words = find(path, kind, value)
        return None if not words and path.split(".")[-1] in MAY_BE_ABSENT else _cite(kind, value, words)

    table = lambda name, spec: [{k: x for k, kind in spec.items() if (x := cited(f"{name}.{i}.{k}", kind, row.get(k)))} for i, row in enumerate(data[name])]
    return {
        "doc_type": data["doc_type"], "fields": {k: x for k, kind in FIELDS.items() if (x := cited(k, kind, data["fields"].get(k)))},
        "lines": table("lines", LINE_FIELDS), "taxes": table("taxes", TAX_FIELDS),
    }


def extract(doc: Document) -> Extracted:
    return Extracted(answer(doc), by=NAMES[doc.einvoice["format"]] if doc.einvoice else None)
