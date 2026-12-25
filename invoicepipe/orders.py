"""An invoice against what was ordered, what arrived, and what was billed for it before.

The comparison is per item, summed over all deliveries and all invoices of the order, so
an order cannot be billed twice in two halves. A small price difference is let through:
``price_tolerance`` in the company's rules says how much.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from rapidfuzz import fuzz

ZERO = Decimal(0)
SAME_ITEM = 88  # how alike two descriptions must be, in percent, when a scan misread a letter


@dataclass
class Billed:
    """One line of an invoice, as far as the comparison needs it."""

    description: str
    quantity: Decimal
    amount: Decimal
    price: Decimal | None = None
    path: str = ""
    ref: str = ""


@dataclass
class Item:
    name: str
    ordered: Decimal = ZERO
    received: Decimal = ZERO
    before: Decimal = ZERO
    billed: Decimal = ZERO
    value: Decimal = ZERO  # ordered, in money
    worth: Decimal = ZERO  # billed so far and now, in money
    prices: list[Decimal] = field(default_factory=list)
    service: bool = False  # nothing arrives in the warehouse for a service
    refs: set[str] = field(default_factory=set)


@dataclass
class Problem:
    code: str
    message: str
    paths: list[str]


def key(text: str | None) -> str:
    """Letters and digits only. A multiplication sign is read as an x as often as not."""
    return re.sub(r"[\W_]+", "", (text or "").replace("×", "x")).casefold()


def allowed(base: Decimal, tolerance: dict[str, str]) -> Decimal:
    return min(abs(base) * Decimal(tolerance["percent"]) / 100, Decimal(tolerance["most"]))


def _n(value: Decimal) -> str:
    return f"{value.normalize():f}"


def compare(order: dict[str, Any], receipts: Iterable[dict[str, Any]], earlier: Iterable[Billed], lines: list[Billed], tolerance: dict[str, str]) -> tuple[list[Problem], list[dict[str, Any]]]:
    """The problems, and one row per item with what was ordered, received and billed."""
    items: dict[str, Item] = {}
    for line in order["lines"]:
        item = items.setdefault(key(line["description"]), Item(line["description"], service=bool(line.get("service"))))
        quantity, price = Decimal(line["quantity"]), Decimal(line["unit_price"])
        item.ordered += quantity
        item.value += quantity * price
        item.prices.append(price)
        old = Decimal(line.get("billed", "0"))  # billed before this system was in use
        item.before += old
        item.worth += old * price
    for receipt in receipts:
        for line in receipt["lines"]:
            if (k := key(line["description"])) in items:
                items[k].received += Decimal(line["quantity"])

    def find(text: str) -> Item | None:
        k = key(text)
        if k in items or not k:
            return items.get(k)
        score, best = max(((fuzz.ratio(k, other), other) for other in items), default=(0, ""))
        return items[best] if score >= SAME_ITEM else None

    for line in earlier:
        if item := find(line.description):
            item.before += line.quantity
            item.worth += line.amount
            item.refs.add(line.ref)
    problems: list[Problem] = []
    rows: dict[str, list[str]] = {}
    strangers: list[Billed] = []
    for line in lines:
        item = find(line.description)
        if item is None:
            strangers.append(line)
            continue
        item.billed += line.quantity
        item.worth += line.amount
        rows.setdefault(item.name, []).append(line.path)
        top = max(item.prices)
        if line.price is not None and (line.price - top) * abs(line.quantity) > allowed(top * line.quantity, tolerance):
            problems.append(Problem("order_price", f"{item.name} costs {line.price:,.2f}, and {top:,.2f} was agreed.", [f"{line.path}.unit_price"]))
    for line in strangers:
        problems.append(Problem("order_items", f"{line.description or 'A line without a description'} was not ordered.", [f"{line.path}.description"]))
    for item in items.values():
        if not item.billed:
            continue
        paths = [f"{p}.quantity" for p in rows[item.name]]
        so_far = item.before + item.billed
        earlier_text = f", {_n(item.before)} of them before" + (f" on {', '.join(sorted(item.refs))}" if item.refs else "") if item.before else ""
        if so_far > item.ordered:
            problems.append(Problem("order_quantity", f"{item.name}: {_n(so_far)} billed{earlier_text}, {_n(item.ordered)} ordered.", paths))
        elif not item.service and so_far > item.received:
            problems.append(Problem("goods_received", f"{item.name}: {_n(so_far)} billed{earlier_text}, {_n(item.received)} received so far.", paths))
        elif item.worth - item.value > allowed(item.value, tolerance) and not any(p.code == "order_price" and p.message.startswith(item.name) for p in problems):
            problems.append(Problem("order_price", f"{item.name}: {item.worth:,.2f} billed in all, {item.value:,.2f} ordered.", [f"{p}.amount" for p in rows[item.name]]))
    table = [{"item": x.name, "ordered": _n(x.ordered), "received": None if x.service else _n(x.received), "before": _n(x.before), "billed": _n(x.billed),
              "ok": x.before + x.billed <= x.ordered and (x.service or x.before + x.billed <= x.received)} for x in items.values()]
    table += [{"item": x.description, "ordered": "0", "received": None, "before": "0", "billed": _n(x.quantity), "ok": False} for x in strangers]
    return problems, table
