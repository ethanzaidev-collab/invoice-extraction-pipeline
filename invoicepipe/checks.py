"""The checks between an extraction and the ledger. No model takes part in any of this.

Every check says what it compared, so a reviewer sees the sum that did not work and not
just a red mark. ``level`` is what a failure leads to: ``review`` (a person must look) or
``high`` (a person must look at this one alone and say why it is all right).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from typing import Any

from rapidfuzz import fuzz

from invoicepipe import values as v
from invoicepipe.ground import Extraction, Hints, Value
from invoicepipe.words import Document

CENT = Decimal("0.01")
MONTH_FIRST = {"US"}
REQUIRED = ("vendor_name", "invoice_number", "issue_date", "currency", "subtotal", "total")
UNUSUAL_FACTOR = 4
OLDEST_DAYS, LONGEST_TERMS, NEAR_DAYS = 400, 180, 10


@dataclass
class Check:
    code: str
    ok: bool
    message: str
    level: str = "review"
    fields: list[str] = field(default_factory=list)
    # A sum as printed parts, for example [["", "1240.00"], ["+", "99.20"]] with result and printed.
    equation: dict[str, Any] | None = None

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Past:
    """An invoice that was received earlier, as far as duplicate checks need it."""

    id: str
    vendor_id: str | None
    number: str | None
    issue_date: str | None
    total: str | None
    sha256: str = ""


def rounded(value: Decimal) -> set[Decimal]:
    """The product in cents. Vendors round a half either way, so both are right."""
    return {value.quantize(CENT, ROUND_HALF_UP), value.quantize(CENT, ROUND_HALF_EVEN)}


def match_vendor(name: str | None, tax_id: str | None, vendors: Iterable[dict]) -> tuple[dict | None, dict | None]:
    """The vendor on file, or the one whose name is suspiciously close."""
    simple = lambda s: re.sub(r"[\W_]+", "", s or "").casefold()
    wanted = simple(name)
    close: tuple[float, dict | None] = (0, None)
    for vendor in vendors:
        if wanted and simple(vendor["name"]) == wanted:
            return vendor, None
        score = max(fuzz.ratio(wanted, simple(vendor["name"])), 100 if tax_id and simple(tax_id) == simple(vendor["tax_id"]) else 0)
        if score > close[0]:
            close = (score, vendor)
    return None, close[1] if close[0] >= 82 else None


def hints_for(vendor: dict | None) -> Hints:
    if vendor is None:
        return Hints()
    return Hints(day_first=vendor["country"] not in MONTH_FIRST, currency=vendor["currency"])


def number_shape(number: str) -> tuple[str, int]:
    body = re.sub(r"[^A-Z0-9]", "", re.sub(r"^CN\W*", "", number.upper()))
    return re.sub(r"\d", "", body), sum(c.isdigit() for c in body)


def run(ext: Extraction, doc: Document, vendor: dict | None, similar: dict | None, orders: dict[str, dict], past: Iterable[Past], sha256: str, today: date) -> list[Check]:
    out: list[Check] = []
    out += _arithmetic(ext)
    out += _evidence(ext, out)
    out += _number_style(ext, doc)
    out += _hidden(doc)
    out += _dates(ext, today)
    out += _vendor(ext, vendor, similar)
    out += _duplicates(ext, vendor, past, sha256)
    out += _order(ext, vendor, orders)
    return out


# Sums


def _equation(parts: list[tuple[str, Decimal]], result: Decimal, printed: Decimal) -> dict[str, Any]:
    return {"parts": [[sign, f"{value:f}"] for sign, value in parts], "result": f"{result:.2f}", "printed": f"{printed:.2f}", "difference": f"{printed - result:.2f}"}


def _arithmetic(ext: Extraction) -> list[Check]:
    out: list[Check] = []
    f = ext.fields
    zero = Decimal(0)
    good = 0
    for i, line in enumerate(ext.lines):
        quantity, price, amount = (line[k].number for k in ("quantity", "unit_price", "amount"))
        paths = [f"lines.{i}.{k}" for k in ("quantity", "unit_price", "amount")]
        if None in (quantity, price, amount):
            out.append(Check("line_math", False, f"Line {i + 1} is incomplete, so it cannot be recalculated.", fields=paths))
        elif amount not in rounded(quantity * price):
            product = (quantity * price).quantize(CENT, ROUND_HALF_UP)
            out.append(Check("line_math", False, f"Line {i + 1}: quantity times price is not the amount.", fields=paths,
                             equation=_equation([("", quantity), ("×", price)], product, amount)))
        else:
            good += 1
    if ext.lines and good == len(ext.lines):
        out.append(Check("line_math", True, f"Quantity times price is right on all {good} lines.",
                         fields=[f"lines.{i}.{k}" for i in range(good) for k in ("quantity", "unit_price", "amount")]))
    if not ext.lines:
        out.append(Check("lines", False, "No line items were found."))

    subtotal, total = f["subtotal"].number, f["total"].number
    amounts = [line["amount"].number for line in ext.lines]
    if subtotal is not None and amounts and None not in amounts:
        added = sum(amounts, zero)
        out.append(Check("lines_sum", added == subtotal, "The lines add up to the subtotal." if added == subtotal else "The lines do not add up to the subtotal.",
                         fields=["subtotal", *(f"lines.{i}.amount" for i in range(len(amounts)))],
                         equation=_equation([("", amounts[0]), *(("+", a) for a in amounts[1:])], added, subtotal)))

    discount, shipping = f["discount"].number or zero, f["shipping"].number or zero
    taxes = [(row["rate"].number, row["base"].number, row["amount"].number) for row in ext.taxes]
    if subtotal is not None:
        net = subtotal - discount + shipping
        for i, (rate, base, amount) in enumerate(taxes):
            paths = [f"taxes.{i}.{k}" for k in ("rate", "base", "amount")]
            if rate is None or amount is None:
                out.append(Check("tax_math", False, "A tax rate or tax amount is missing.", fields=paths))
                continue
            if base is not None:
                bases = [base]
            elif len(taxes) == 1:
                bases = [net, subtotal - discount] if shipping else [net]  # some vendors do not tax freight
            else:
                out.append(Check("tax_math", False, f"The amount taxed at {rate:f}% is not printed, so the tax cannot be recalculated.", fields=paths))
                continue
            fits = [b for b in bases if amount in rounded(b * rate / 100)]
            shown = (fits or bases)[0]
            out.append(Check("tax_math", bool(fits), f"Tax at {rate:f}% is right." if fits else f"Tax at {rate:f}% does not match its rate.", fields=paths,
                             equation=_equation([("", shown), ("×", rate / 100)], (shown * rate / 100).quantize(CENT, ROUND_HALF_UP), amount)))
        printed_bases = [base for _, base, _ in taxes]
        if len(taxes) > 1 and None not in printed_bases:
            added = sum(printed_bases, zero)
            out.append(Check("tax_bases", added == net, "The taxed amounts add up to the net total." if added == net else "The taxed amounts do not add up to the net total.",
                             fields=[f"taxes.{i}.base" for i in range(len(taxes))],
                             equation=_equation([("", printed_bases[0]), *(("+", b) for b in printed_bases[1:])], added, net)))
        out += _line_rates(ext, taxes, subtotal, net)
        tax_amounts = [amount for _, _, amount in taxes]
        printed_tax = f["tax_total"].number
        if None not in tax_amounts:
            tax = sum(tax_amounts, zero)
            if printed_tax is not None and len(taxes) >= 1 and f["tax_total"].words != ext.taxes[0]["amount"].words:
                out.append(Check("tax_sum", tax == printed_tax, "The taxes add up to the printed tax total." if tax == printed_tax else "The taxes do not add up to the printed tax total.",
                                 fields=["tax_total", *(f"taxes.{i}.amount" for i in range(len(taxes)))],
                                 equation=_equation([("", tax_amounts[0]), *(("+", a) for a in tax_amounts[1:])], tax, printed_tax)))
            if not taxes and printed_tax is not None:
                tax = printed_tax
            if total is not None:
                parts = [("", subtotal)] + ([("−", discount)] if discount else []) + ([("+", shipping)] if shipping else []) + [("+", a) for a in tax_amounts or ([printed_tax] if printed_tax else [])]
                added = net + tax
                out.append(Check("total", added == total, "Subtotal, discount, shipping and tax add up to the total." if added == total else "The parts do not add up to the total.",
                                 fields=["subtotal", "discount", "shipping", "total", *(f"taxes.{i}.amount" for i in range(len(taxes)))],
                                 equation=_equation(parts, added, total)))
    if total is not None:
        fits = (total < 0) == (ext.doc_type == "credit_note")
        if not fits or ext.doc_type == "credit_note":
            out.append(Check("sign", fits, "The amounts of this credit note are negative." if fits else "The sign of the total does not fit the type of document.", fields=["total"]))
    return out


def _line_rates(ext: Extraction, taxes: list[tuple], subtotal: Decimal, net: Decimal) -> list[Check]:
    """Where lines carry their own tax rate, the lines of each rate have to give the amount taxed at it."""
    rows = [(line["tax_rate"].number, line["amount"].number) for line in ext.lines]
    if not taxes or all(rate is None for rate, _ in rows):
        return []
    paths = [f"lines.{i}.tax_rate" for i in range(len(rows))]
    known = {rate for rate, _, _ in taxes}
    strange = [i for i, (rate, _) in enumerate(rows) if rate not in known]
    if strange:
        i = strange[0]
        shown = "no tax rate" if rows[i][0] is None else f"a tax rate of {rows[i][0]:f}%"
        return [Check("line_rates", False, f"Line {i + 1} has {shown}, which the totals do not list.", fields=[paths[i] for i in strange])]
    if len(taxes) == 1 or any(base is None for _, base, _ in taxes) or any(amount is None for _, amount in rows):
        return []
    sums = {rate: sum((a for r, a in rows if r == rate), Decimal(0)) for rate in known}
    gaps = {rate: base - sums[rate] for rate, base, _ in taxes}
    # Discount and shipping are taxed either all at one rate or shared out in proportion.
    extra = net - subtotal
    at_one_rate = sum(gap != 0 for gap in gaps.values()) <= (1 if extra else 0)
    shared = bool(subtotal) and all(abs(gap - extra * sums[rate] / subtotal) <= 2 * CENT for rate, gap in gaps.items())
    fits = at_one_rate or shared
    return [Check("line_rates", fits, "The lines of each tax rate give the amount taxed at it." if fits else "The lines of a tax rate do not give the amount taxed at it.", fields=paths)]


def _number_style(ext: Extraction, doc: Document) -> list[Check]:
    """One document writes its amounts one way. Scans are left out: there a comma is easily read as a point."""
    words = doc.by_id()
    styles = {re.sub(r"[^.,]", "", x.raw)[-1:] for _, x in ext.all() if x.kind == "money" and x.value and x.words and all(i in words and words[i].source == "text" for i in x.words)}
    if len(styles) > 1:
        return [Check("number_style", False, "Some amounts use a decimal comma and some a decimal point.")]
    return []


# Was it really on the page?


def _evidence(ext: Extraction, sums: list[Check]) -> list[Check]:
    out: list[Check] = []
    missing = [name for name in REQUIRED if ext.fields[name].status == "missing"]
    if missing:
        out.append(Check("required", False, "Not found on the document: " + ", ".join(label(n).lower() for n in missing) + ".", fields=missing))
    # A sum that works settles which of two readings of an amount was right.
    settled = {path for check in sums if (check.ok and check.equation) or (check.ok and check.code == "line_math") for path in check.fields}
    open_ = [(path, x) for path, x in ext.all() if x.status == "unconfirmed" or (x.status == "doubtful" and path not in settled)]
    for path, x in open_[:12]:
        out.append(Check("evidence", False, f"{label(path)}: {x.note}", fields=[path]))
    if len(open_) > 12:
        out.append(Check("evidence", False, f"{len(open_) - 12} more values could not be confirmed.", fields=[p for p, _ in open_[12:]]))
    if not open_:
        out.append(Check("evidence", True, "Every value was read from the page."))
    if ext.problems:
        out.append(Check("answer", False, "The extractor's answer was malformed: " + " ".join(ext.problems[:3])))
    return out


LABELS = {"vendor_name": "Vendor", "vendor_tax_id": "Tax number", "po_number": "Purchase order", "issue_date": "Issued", "due_date": "Due", "tax_total": "Total tax"}


def label(path: str) -> str:
    if path in LABELS:
        return LABELS[path]
    parts = path.split(".")
    if len(parts) == 3:
        return f"{'Line' if parts[0] == 'lines' else 'Tax'} {int(parts[1]) + 1} {parts[2].replace('_', ' ')}"
    return path.replace("_", " ").capitalize()


def _hidden(doc: Document) -> list[Check]:
    hidden = [h for h in doc.hidden if h["kind"] == "hidden"]
    other = [h for h in doc.hidden if h["kind"] == "mismatch"]
    out = []
    if hidden:
        out.append(Check("hidden_text", False, f'The file holds text that cannot be seen on the page ({hidden[0]["reason"]}): "{hidden[0]["text"][:140]}"', "high"))
    for item in other[:3]:
        out.append(Check("text_differs", False, f'The text inside the file says "{item["text"][:40]}", but {item["reason"]}.', "high"))
    if not doc.hidden:
        out.append(Check("hidden_text", True, "No hidden text."))
    return out


# Against what the company already knows


def _dates(ext: Extraction, today: date) -> list[Check]:
    issued, due = (date.fromisoformat(x) if (x := ext.fields[k].value) and ext.fields[k].kind == "date" else None for k in ("issue_date", "due_date"))
    problems = []
    if issued and issued > today:
        problems.append("The issue date is in the future.")
    if issued and issued < today - timedelta(days=OLDEST_DAYS):
        problems.append("The issue date is more than a year ago.")
    if issued and due and due < issued:
        problems.append("The due date is before the issue date.")
    if issued and due and due > issued + timedelta(days=LONGEST_TERMS):
        problems.append("The due date is more than half a year after the issue date.")
    if problems:
        return [Check("dates", False, " ".join(problems), fields=["issue_date", "due_date"])]
    return [Check("dates", True, "The dates make sense.", fields=["issue_date", "due_date"])] if issued else []


def _vendor(ext: Extraction, vendor: dict | None, similar: dict | None) -> list[Check]:
    f = ext.fields
    if vendor is None:
        if similar:
            message = f'The vendor is not on file, but the name or tax number is close to "{similar["name"]}". Check that nobody is posing as them.'
            return [Check("vendor", False, message, "high", ["vendor_name", "vendor_tax_id"])]
        return [Check("vendor", False, "This vendor is not on file.", fields=["vendor_name"])]
    out = [Check("vendor", True, f"{vendor['name']} is on file.", fields=["vendor_name"])]
    simple = lambda s: re.sub(r"\W", "", s or "").upper()
    if f["vendor_tax_id"].value and simple(f["vendor_tax_id"].value) != simple(vendor["tax_id"]):
        out.append(Check("tax_id", False, f"The tax number is not the one on file ({vendor['tax_id']}).", fields=["vendor_tax_id"]))
    account = f["bank_account"].value
    if account:
        same = v.normal_account(account) == v.normal_account(vendor["bank_account"])
        if same:
            out.append(Check("bank_account", True, "The bank account is the one on file.", "high", ["bank_account"]))
        else:
            message = f"The bank account is not the one on file, which ends in {vendor['bank_account'][-4:]}. Call the vendor on a known number before accepting it."
            if not v.account_checksum_ok(v.normal_account(account)):
                message += " Its check digits are wrong too, so it may have been misread."
            out.append(Check("bank_account", False, message, "high", ["bank_account"]))
    if f["currency"].value and f["currency"].value != vendor["currency"]:
        out.append(Check("currency", False, f"This vendor normally bills in {vendor['currency']}.", fields=["currency"]))
    number = f["invoice_number"].value
    shapes = {number_shape(n) for n in vendor.get("past_numbers", [])}
    if number and shapes and number_shape(number) not in shapes:
        out.append(Check("number_format", False, f'The number does not look like this vendor\'s other numbers, such as {vendor["past_numbers"][0]}.', fields=["invoice_number"]))
    total = f["total"].number
    history = [Decimal(x) for x in vendor.get("past_totals", [])]
    if total is not None and history:
        limit = max(history) * UNUSUAL_FACTOR
        if abs(total) > limit:
            out.append(Check("unusual_amount", False, f"The total is {abs(total) / max(history):.0f} times the largest invoice this vendor has sent.", "high", ["total"]))
        else:
            out.append(Check("unusual_amount", True, "The amount is in this vendor's usual range.", "high", ["total"]))
    return out


def _duplicates(ext: Extraction, vendor: dict | None, past: Iterable[Past], sha256: str) -> list[Check]:
    f = ext.fields
    number, total, issued = f["invoice_number"].value, f["total"].value, f["issue_date"].value
    near: Past | None = None
    for old in past:
        if old.sha256 and old.sha256 == sha256:
            return [Check("duplicate", False, f"The same file was received before, as {old.id}.", "duplicate")]
        if vendor is None or old.vendor_id != vendor["id"]:
            continue
        if number and old.number and v.normal_number(number) == v.normal_number(old.number):
            return [Check("duplicate", False, f"{vendor['name']} already sent invoice {old.number}, received as {old.id}.", "duplicate", ["invoice_number"])]
        if total and old.total == total and issued and old.issue_date and abs((date.fromisoformat(issued) - date.fromisoformat(old.issue_date)).days) <= NEAR_DAYS:
            near = near or old
    if near:
        return [Check("possible_duplicate", False, f"Same vendor and same total as {near.id} (number {near.number}, dated {near.issue_date}).", fields=["total", "issue_date"])]
    return [Check("duplicate", True, "Not received before.")]


def _order(ext: Extraction, vendor: dict | None, orders: dict[str, dict]) -> list[Check]:
    number = ext.fields["po_number"].value
    if not number:
        return []
    order = orders.get(number.upper())
    if order is None:
        return [Check("purchase_order", False, f"Purchase order {number} does not exist.", fields=["po_number"])]
    if vendor and order["vendor_id"] != vendor["id"]:
        return [Check("purchase_order", False, f"Purchase order {number} was placed with another vendor.", fields=["po_number"])]
    problems, paths = [], ["po_number"]
    if order["currency"] != ext.fields["currency"].value:
        problems.append(f"the order is in {order['currency']}")
    subtotal = ext.fields["subtotal"].number
    if subtotal is not None and subtotal > Decimal(order["net_total"]):
        problems.append(f"{subtotal:,.2f} was billed and {Decimal(order['net_total']):,.2f} was ordered")
        paths.append("subtotal")
    simple = lambda s: re.sub(r"\W+", "", s or "").casefold()
    ordered: dict[str, Decimal] = {}
    for line in order["lines"]:
        ordered[simple(line["description"])] = ordered.get(simple(line["description"]), Decimal(0)) + Decimal(line["quantity"])
    billed: dict[str, tuple[Decimal, str, str]] = {}
    for i, line in enumerate(ext.lines):
        key, quantity = simple(line["description"].value), line["quantity"].number
        if quantity is not None:
            billed[key] = (billed.get(key, (Decimal(0), "", ""))[0] + quantity, line["description"].value or "", f"lines.{i}.quantity")
    for key, (quantity, name, path) in billed.items():
        if key in ordered and quantity > ordered[key]:
            problems.append(f"{quantity.normalize():f} × {name} was billed and {ordered[key].normalize():f} was ordered")
            paths.append(path)
    if problems:
        return [Check("purchase_order", False, f"Purchase order {number}: " + "; ".join(problems[:4]) + ".", fields=paths)]
    return [Check("purchase_order", True, f"Matches purchase order {number}.", fields=["po_number"])]


def route(checks: list[Check]) -> str:
    """Where the invoice goes. The extractor has no say in this."""
    failed = {c.level for c in checks if not c.ok}
    for level, status in (("duplicate", "duplicate"), ("high", "high_risk"), ("review", "needs_review")):
        if level in failed:
            return status
    return "ready"


__all__ = ["Check", "Past", "Value", "hints_for", "match_vendor", "route", "run"]
