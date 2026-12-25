"""From an extractor's answer to values that are read from the page.

The extractor (a language model or the offline rules) answers with word numbers and with
what it thinks the words say. It is trusted with neither. For every field this module
takes the cited words, reads the value from them in code, and compares. A field is

* ``confirmed`` when the words exist, can be read, and agree with the answer,
* ``doubtful`` when they do, but a second look at the scan read something else, or a sign
  in the amount was misread. A sum that works settles it, see checks.py,
* ``unconfirmed`` when anything else is the case. The note says what.
* ``missing`` when the extractor found nothing.

The place on the page always comes from the words. An extractor cannot supply positions.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any

from invoicepipe import kinds
from invoicepipe import values as v
from invoicepipe.words import Document, Word

FIELDS: dict[str, str] = {
    "vendor_name": "text", "vendor_tax_id": "id", "invoice_number": "id", "issue_date": "date", "due_date": "date",
    "currency": "currency", "po_number": "id", "bank_account": "account", "subtotal": "money", "discount": "money",
    "shipping": "money", "tax_total": "money", "total": "money",
}
LINE_FIELDS = {"description": "text", "quantity": "quantity", "unit_price": "money", "tax_rate": "rate", "amount": "money"}
TAX_FIELDS = {"rate": "rate", "base": "money", "amount": "money"}
MAX_LINES = 400
MAX_WORDS = 40


@dataclass
class Value:
    kind: str
    value: str | None = None  # canonical: 1234.50, 2026-11-04, EUR
    raw: str = ""  # the words as printed
    words: list[int] = field(default_factory=list)
    places: list[dict[str, float]] = field(default_factory=list)  # one box per printed line
    status: str = "missing"
    note: str = ""

    @property
    def number(self) -> Decimal | None:
        return Decimal(self.value) if self.value is not None and self.kind in ("money", "quantity", "rate") else None


@dataclass
class Extraction:
    doc_type: str = "invoice"
    fields: dict[str, Value] = field(default_factory=dict)
    lines: list[dict[str, Value]] = field(default_factory=list)
    taxes: list[dict[str, Value]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # malformed parts of the answer
    starts: list[int] = field(default_factory=lambda: [1])  # pages on which a document starts

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Extraction:
        table = lambda rows: [{k: Value(**x) for k, x in row.items()} for row in rows]
        return cls(data["doc_type"], {k: Value(**x) for k, x in data["fields"].items()}, table(data["lines"]), table(data["taxes"]), list(data["problems"]), list(data.get("starts", [1])))

    def all(self) -> list[tuple[str, Value]]:
        out = list(self.fields.items())
        out += [(f"lines.{i}.{k}", x) for i, row in enumerate(self.lines) for k, x in row.items()]
        out += [(f"taxes.{i}.{k}", x) for i, row in enumerate(self.taxes) for k, x in row.items()]
        return out

    def get(self, path: str) -> Value | None:
        return dict(self.all()).get(path)


@dataclass(frozen=True)
class Hints:
    """What is known from the vendor file, once the vendor is recognised."""

    day_first: bool | None = None
    currency: str | None = None


def canonical(kind: str, text: str, hints: Hints = Hints()) -> tuple[str | None, str]:
    """Read ``text`` as a value of this kind. Returns the canonical form, or None and why."""
    if kind == "money":
        value = v.parse_money(text)
        return (f"{value:.2f}", "") if value is not None else (None, "cannot be read as an amount")
    if kind == "quantity":
        value = v.parse_quantity(text)
        return (f"{value.normalize():f}", "") if value is not None else (None, "cannot be read as a quantity")
    if kind == "rate":
        value = v.parse_rate(text)
        return (f"{value.normalize():f}", "") if value is not None else (None, "cannot be read as a tax rate")
    if kind == "date":
        value, ambiguous = v.parse_date(text, hints.day_first)
        if ambiguous:
            return None, "could be day/month or month/day"
        return (value.isoformat(), "") if value else (None, "cannot be read as a date")
    if kind == "currency":
        code = v.parse_currency(text)
        if code == "USD" and "US" not in text.upper() and hints.currency in ("SGD", "USD"):
            code = hints.currency  # a bare $ is the vendor's own dollar
        return (code, "") if code else (None, "no currency sign or code")
    if kind == "account":
        account = v.normal_account(text)
        found = re.search(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}$", account)
        while found and not v.account_checksum_ok(found[0]) and (later := re.search(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}$", account[found.start() + 1 :])):
            account, found = account[found.start() + 1 :], later
        return (found[0], "") if found else (None, "does not look like an account number")
    body = v.clean(text).strip(" ,;|")
    if kind == "id":
        body = body.strip(".:# ")
        return (body, "") if re.search(r"\d", body) and len(body) <= 40 else (None, "does not look like a number or code")
    body = "".join(c for c in body if unicodedata.category(c) not in ("Cc", "Cf", "Co", "Cn", "Cs"))  # letters nobody sees, or that turn the text around
    return (body, "") if body else (None, "is empty")


_NOTHING = re.compile(r"\s*(?:n\s?[./]?\s?a\.?|none|nil|not applicable|[-\u2013\u2014_./]+)\s*", re.IGNORECASE)


def _simple(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).casefold()


def _agree(kind: str, page: str, answer: str) -> bool:
    if kind in ("text", "id"):
        return _simple(page) == _simple(answer)
    return page == answer


def _unglued(raw: str, answer: str) -> str | None:
    """``Invoice no.VL2026/3060`` where OCR lost a space: drop the label if that is all that is left over."""
    if answer and raw != answer and raw.endswith(answer):
        rest = raw[: -len(answer)]
        if not any(c.isdigit() for c in rest) and any(c.islower() for c in rest) and (rest[-1].islower() or rest[-1] in ".:# "):
            return answer
    return None


def places_of(words: list[Word]) -> list[dict[str, float]]:
    boxes: dict[tuple[int, int], list[Word]] = {}
    for word in words:
        boxes.setdefault((word.page, word.line), []).append(word)
    return [{"page": page, "x0": round(min(w.x0 for w in row), 5), "y0": round(min(w.y0 for w in row), 5),
             "x1": round(max(w.x1 for w in row), 5), "y1": round(max(w.y1 for w in row), 5)} for (page, _), row in boxes.items()]


def ground_value(kind: str, item: Any, words: dict[int, Word], hints: Hints = Hints(), masked: frozenset[int] = frozenset()) -> Value:
    if item is None or item == {}:
        return Value(kind)
    if not isinstance(item, dict):
        return Value(kind, status="unconfirmed", note="The extractor's answer for this field is malformed.")
    answer = item.get("value")
    answer = "" if answer is None else str(answer)[:300]
    cited = item.get("words")
    if not answer and not cited:
        return Value(kind)
    guess = canonical(kind, answer, hints)[0]
    if not isinstance(cited, list) or not cited or len(cited) > MAX_WORDS or not all(type(i) is int and i in words for i in cited):
        return Value(kind, guess, status="unconfirmed", note="No matching text was found on the page.")
    used = sorted({i: words[i] for i in cited}.values(), key=lambda w: w.id)
    raw = " ".join(w.text for w in used)
    if kind != "text" and _NOTHING.fullmatch(raw) and (not answer or _NOTHING.fullmatch(answer)):
        return Value(kind)  # "n/a" in the box for the order number: the page says that there is none
    out = Value(kind, raw=raw, words=[w.id for w in used], places=places_of(used))
    if len({w.page for w in used}) > 1 or (kind in ("money", "quantity", "rate") and len({w.line for w in used}) > 1):
        out.value, out.status, out.note = guess, "unconfirmed", "The cited words are not in one place."
        return out
    reading, reason = canonical(kind, raw, hints)
    if kind == "id" and (part := _unglued(raw, v.clean(answer))):
        reading, reason = part, ""
    repaired = kind == "money" and reading is None and all(w.source != "text" for w in used) and v.repair_money(raw)
    if repaired:
        reading = f"{repaired:.2f}"
        guess = guess or (f"{again:.2f}" if (again := v.repair_money(answer)) is not None else None)
    if reading is None:
        out.value, out.status, out.note = guess, "unconfirmed", f'"{raw[:60]}" {reason}.'
        return out
    out.value = reading
    hidden = kind == "account" and any(w.id in masked for w in used)  # it was only asked to point at this one
    if not answer and kind != "text" and not hidden:
        out.status, out.note = "unconfirmed", "The extractor pointed at this place without saying what it reads there."
        return out
    if answer and not hidden and (guess is None or not _agree(kind, reading, guess)):
        out.status, out.note = "unconfirmed", f'The page says "{raw[:60]}", the extractor answered "{answer[:60]}".'
        return out
    doubts = [w for w in used if w.doubt]
    if doubts:
        out.status = "doubtful"
        out.note = "A second look at the scan read " + ", ".join(f'"{w.doubt}" for "{w.text}"' for w in doubts[:3]) + "."
        return out
    if repaired:
        out.status, out.note = "doubtful", f'The scan shows "{raw[:60]}", which was taken for {reading}.'
        return out
    out.status = "confirmed"
    return out


def ground(answer: Any, doc: Document, hints: Hints = Hints(), masked: frozenset[int] = frozenset()) -> Extraction:
    """Check a whole answer. Anything of the wrong shape is noted and left out, never raised."""
    words = doc.by_id()
    out = Extraction()
    if not isinstance(answer, dict):
        out.problems.append("The extractor did not return an object.")
        answer = {}
    said = answer.get("doc_type")
    out.doc_type = said if said in kinds.KINDS else "invoice"
    if said is not None and said not in kinds.KINDS:
        out.problems.append(f"Unknown type of document: {str(said)[:40]}")
    out.starts = kinds.starts(answer.get("starts"), len(doc.pages))
    fields = answer.get("fields")
    if not isinstance(fields, dict):
        out.problems.append("The answer has no fields.")
        fields = {}
    unknown = [str(k)[:40] for k in fields if k not in FIELDS]
    if unknown:
        out.problems.append("Ignored unknown fields: " + ", ".join(unknown[:5]))
    for name, kind in FIELDS.items():
        out.fields[name] = ground_value(kind, fields.get(name), words, hints, masked)
    for name, spec, target in (("lines", LINE_FIELDS, out.lines), ("taxes", TAX_FIELDS, out.taxes)):
        rows = answer.get(name) or []
        if not isinstance(rows, list):
            out.problems.append(f"The answer's {name} are not a list.")
            continue
        for row in rows[:MAX_LINES]:
            if not isinstance(row, dict):
                out.problems.append(f"One of the {name} is malformed.")
                continue
            target.append({key: ground_value(kind, row.get(key), words, hints, masked) for key, kind in spec.items()})
    # A discount is stored as the amount taken off, however the vendor writes its sign.
    discount = out.fields["discount"]
    if discount.value is not None:
        size = abs(Decimal(discount.value))
        discount.value = f"{-size if out.doc_type == 'credit_note' else size:.2f}"
    return out
