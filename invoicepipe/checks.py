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

from invoicepipe import kinds
from invoicepipe import orders as order_book
from invoicepipe import values as v
from invoicepipe.accounts import account_like, find_accounts
from invoicepipe.coding import Suggestion
from invoicepipe.ground import Extraction, Hints, Value, places_of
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
    compare: list[list[str]] = field(default_factory=list)  # two things that should be the same, each with a name
    places: list[dict[str, float]] = field(default_factory=list)  # what the page says instead, where that is not a value of the invoice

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
    po_number: str | None = None
    lines: list[order_book.Billed] = field(default_factory=list)
    subtotal: Decimal = Decimal(0)


# What applies when a company has not set its own rules.
RULES: dict[str, Any] = {
    "price_tolerance": {"percent": "2", "most": "25.00"},
    "passes_alone_up_to": {},
    "approval_limits": {},
    "second_person": True,
}


@dataclass
class Books:
    """What the company already knows, as far as an invoice is compared with it."""

    orders: dict[str, dict[str, Any]] = field(default_factory=dict)
    receipts: list[dict[str, Any]] = field(default_factory=list)
    past: list[Past] = field(default_factory=list)
    rules: dict[str, Any] = field(default_factory=lambda: dict(RULES))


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
    """The letters of a number and how many digits it has: WT-04321 is (WT, 5)."""
    body = re.sub(r"[^A-Z0-9]", "", number.upper())
    return re.sub(r"\d", "", body), sum(c.isdigit() for c in body)


def run(ext: Extraction, doc: Document, vendor: dict | None, similar: dict | None, books: Books, sha256: str, today: date) -> list[Check]:
    if ext.doc_type not in kinds.BOOKABLE:
        message = f"This looks like {kinds.NAMED[ext.doc_type]}, not an invoice. Nothing will be booked for it."
        return [Check("document_type", False, message), *_hidden(doc), *_duplicates(ext, None, books.past, sha256)]
    out: list[Check] = _kind(ext, doc)
    data = _einvoice(ext, doc)
    out += data
    out += _arithmetic(ext)
    out += _evidence(ext, out, {path for c in data if not c.ok for path in c.fields})
    out += _number_style(ext, doc)
    out += _hidden(doc)
    out += _dates(ext, today)
    out += _vendor(ext, vendor, similar)
    out += _on_the_page(ext, doc, vendor, books.orders)
    copies = _duplicates(ext, vendor, books.past, sha256)
    out += copies
    if not any(c.level == "duplicate" and not c.ok for c in copies):  # a copy bills everything twice, which says nothing new
        out += _order(ext, vendor, books)
    out += _size(ext, books.rules)
    return out


# What it is


def _kind(ext: Extraction, doc: Document) -> list[Check]:
    """The extractor and the headings have to agree on what this is, and that it is one document."""
    found = kinds.headings(doc)
    out: list[Check] = []
    first = [h for h in found if h.page == 0]
    if first and ext.doc_type not in {h.kind for h in first}:
        out.append(Check("document_type", False, f'The page is headed "{first[0].text}", and it was read as {kinds.NAMED[ext.doc_type]}.'))
    number = v.normal_number(ext.fields["invoice_number"].value or "")
    for page in sorted({h.page for h in found if h.page > 0 and h.kind in kinds.BOOKABLE}):
        if not number or number not in v.normal_number("".join(w.text for w in doc.words if w.page == page)):
            out.append(Check("several_documents", False, f"Page {page + 1} has its own heading and does not show this invoice's number. The file may hold more than one invoice."))
            break
    if len(ext.starts) > 1 and not out:
        out.append(Check("several_documents", False, f"Another document seems to start on page {ext.starts[1]}."))
    return out


CORE = ("invoice_number", "vendor_name", "issue_date", "due_date", "currency", "bank_account", "subtotal", "total")


def _einvoice(ext: Extraction, doc: Document) -> list[Check]:
    """The data inside an e-invoice against the page it travels with."""
    data = doc.einvoice
    if not data:
        return []
    if "error" in data:
        return [Check("einvoice", False, f"The PDF carries e-invoice data that cannot be used. {data['error']}")]
    out = [Check("einvoice", False, "In the e-invoice data: " + " ".join(data["problems"][:4]))] if data["problems"] else []
    differ = []
    for name in CORE:
        said, here = data["fields"].get(name), ext.fields[name]
        if said is None or (here.value is not None and here.status in ("confirmed", "corrected", "doubtful") and _same(name, said, here.value)):
            continue
        differ.append(name)
    if differ:
        what = "; ".join(f"{label(n).lower()} {data['fields'][n]}" for n in differ[:4])
        first = differ[0]
        inside, printed, places = str(data["fields"][first]), "not there", []
        if first == "bank_account":
            inside = _ends(inside)
            if others := [(words, number) for words, number in find_accounts(doc) if v.account_checksum_ok(number)]:
                printed = _ends(others[0][1])
                places = places_of(others[0][0])
        out.append(Check("einvoice_differs", False, f"The data inside this file says something else than the page: {what}. In Germany, for one, the data counts and not the page.", "high", differ,
                         compare=[[f"{label(first)} in the data", inside], ["On the page", printed]], places=places))
    elif not out:
        drawn = "The values come from the e-invoice itself, nothing had to be recognised." if data.get("places") else "The page and the e-invoice data inside the file say the same."
        out.append(Check("einvoice", True, drawn))
    return out


def _ends(account: str) -> str:
    """Enough of an account to tell two apart, and not enough to pay to."""
    plain = v.normal_account(account)
    return f"{plain[:4]} … {plain[-4:]}"


def _same(name: str, a: str, b: str) -> bool:
    if name in ("subtotal", "total"):
        return Decimal(a) == Decimal(b)
    return order_book.key(a) == order_book.key(b)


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
        if line["description"].value is None:
            out.append(Check("line_text", False, f"Line {i + 1} has no description.", fields=[f"lines.{i}.description"]))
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
            if base is not None and len(taxes) == 1 and base not in (net, subtotal - discount):
                out.append(Check("tax_math", False, "The amount taxed is neither the net total nor the net total without shipping.", fields=paths))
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
            if not taxes and printed_tax:
                tax = printed_tax
                out.append(Check("tax_math", False, "There is a tax amount but no tax rate, so the tax cannot be recalculated.", fields=["tax_total"]))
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


def _evidence(ext: Extraction, sums: list[Check], reported: set[str]) -> list[Check]:
    out: list[Check] = []
    missing = [name for name in REQUIRED if ext.fields[name].status == "missing"]
    if missing:
        out.append(Check("required", False, "Not found on the document: " + ", ".join(label(n).lower() for n in missing) + ".", fields=missing))
    # A sum that works settles which of two readings of an amount was right.
    settled = {path for check in sums if (check.ok and check.equation) or (check.ok and check.code == "line_math") for path in check.fields}
    if ext.taxes and "taxes.0.amount" in settled and ext.fields["tax_total"].words == ext.taxes[0]["amount"].words:
        settled.add("tax_total")  # the same words on the page, so the same proof
    # Where "543.50" is read as "S43.50" in every place, all sums still work. Only a total that was read plainly rules that out.
    if v.parse_money(ext.fields["total"].raw) is None:
        settled -= {path for path, x in ext.all() if x.kind == "money" and v.letter_for_sign(x.raw)}
    open_ = [(path, x) for path, x in ext.all() if path not in reported and (x.status == "unconfirmed" or (x.status == "doubtful" and path not in settled))]
    for path, x in open_[:12]:
        out.append(Check("evidence", False, f"{label(path)}: {x.note}", fields=[path]))
    if len(open_) > 12:
        out.append(Check("evidence", False, f"{len(open_) - 12} more values could not be confirmed.", fields=[p for p, _ in open_[12:]]))
    if not open_:
        out.append(Check("evidence", True, "Every value was read from the page."))
    if ext.problems:
        out.append(Check("answer", False, "The extractor's answer was malformed: " + " ".join(ext.problems[:3])))
    return out


LABELS = {"doc_type": "Type of document", "vendor_name": "Vendor", "vendor_tax_id": "Tax number", "po_number": "Purchase order", "issue_date": "Issued", "due_date": "Due", "tax_total": "Total tax"}


def label(path: str) -> str:
    if path in LABELS:
        return LABELS[path]
    parts = path.split(".")
    if len(parts) == 2:
        return f"{'Line' if parts[0] == 'lines' else 'Tax'} {int(parts[1]) + 1}"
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
        shown = item["reason"].removeprefix("the page shows ")
        out.append(Check("text_differs", False, f'The text inside the file says "{item["text"][:40]}", but {item["reason"]}.', "high", compare=[["Inside the file", item["text"][:40]], ["On the page", shown]]))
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
            out.append(Check("bank_account", False, message, "high", ["bank_account"],
                             compare=[["On this invoice", _ends(account)], ["On file", f"ends in {vendor['bank_account'][-4:]}"]]))
    if f["currency"].value and f["currency"].value != vendor["currency"]:
        out.append(Check("currency", False, f"This vendor normally bills in {vendor['currency']}.", fields=["currency"]))
    number = f["invoice_number"].value
    known = vendor.get("past_credit_numbers" if ext.doc_type == "credit_note" else "past_numbers", [])
    if number and known and number_shape(number) not in {number_shape(n) for n in known}:
        out.append(Check("number_format", False, f"The number does not look like this vendor's other numbers, such as {known[0]}.", fields=["invoice_number"]))
    issued, due = f["issue_date"].value, f["due_date"].value
    if issued and due:
        days = (date.fromisoformat(due) - date.fromisoformat(issued)).days
        if days != vendor["terms_days"]:
            out.append(Check("terms", False, f"Payment is due after {days} days. {vendor['terms_days']} days are agreed with this vendor.", fields=["due_date", "issue_date"]))
    total = f["total"].number
    history = [Decimal(x) for x in vendor.get("past_totals", [])]
    if total is not None and history:
        limit = max(history) * UNUSUAL_FACTOR
        if abs(total) > limit:
            out.append(Check("unusual_amount", False, f"The total is {abs(total) / max(history):.0f} times the largest invoice this vendor has sent.", "high", ["total"]))
        else:
            out.append(Check("unusual_amount", True, "The amount is in this vendor's usual range.", "high", ["total"]))
    return out


def _dates_on(doc: Document, hints: Hints) -> set[str]:
    """Every date printed on the pages."""
    rows: dict[int, list[str]] = {}
    for word in doc.words:
        rows.setdefault(word.line, []).append(word.text)
    found = set()
    for texts in rows.values():
        for size in (1, 2, 3):
            for i in range(len(texts) - size + 1):
                value, _ = v.parse_date(" ".join(texts[i : i + size]), hints.day_first)
                if value:
                    found.add(value.isoformat())
    return found


def _on_the_page(ext: Extraction, doc: Document, vendor: dict | None, orders: dict[str, dict]) -> list[Check]:
    """What the page holds although the extractor did not mention it.

    An extractor that leaves something out, by mistake or because the page told it to, must not
    make the invoice look simpler than it is.
    """
    out: list[Check] = []
    f = ext.fields
    if vendor is None:
        return out
    ours = v.normal_account(vendor["bank_account"])
    accounts = {number for _, number in find_accounts(doc) if v.account_checksum_ok(number)}
    named = v.normal_account(f["bank_account"].value or "")
    if others := sorted(accounts - {ours, named}):
        out.append(Check("other_account", False, f"The page also names the account {others[0][:4]} ... {others[0][-4:]}, which is not the one on file.", "high"))
    if not named and ours in accounts:
        out.append(Check("overlooked", False, "The page names a bank account that was not picked up.", fields=["bank_account"]))
    # The start of a known account is that account, wrapped onto the next line.
    rest = sorted(n for n in {n for _, n in account_like(doc)} - accounts if not ours.startswith(n) and not named.startswith(n))
    if rest and f["bank_account"].status != "corrected" and (named or ours not in accounts):
        # A character may have been misread, so the check digits say nothing about whose account it is.
        out.append(Check("overlooked", False, f"The page holds {rest[0][:4]} ... {rest[0][-4:]}, which looks like a bank account but could not be read with certainty.", fields=["bank_account"]))
    texts = {w.text.strip(".,;:()").upper() for w in doc.words}
    if f["po_number"].value is None and (seen := sorted(texts & set(orders))):
        out.append(Check("overlooked", False, f"The page names purchase order {seen[0]}, which was not picked up.", fields=["po_number"]))
    shapes = {number_shape(n) for n in vendor.get("past_credit_numbers" if ext.doc_type == "credit_note" else "past_numbers", [])}
    taken = {normal for name in ("invoice_number", "vendor_tax_id", "po_number") if (normal := v.normal_number(f[name].value or ""))}
    rivals = sorted(t for t in texts if len(t) >= 5 and number_shape(t) in shapes and v.normal_number(t) not in taken and not v.parse_money(t) and not v.repair_money(t))
    if f["invoice_number"].value and rivals:
        out.append(Check("two_numbers", False, f"The page also holds {rivals[0]}, which looks like an invoice number of this vendor.", fields=["invoice_number"]))
    if f["vendor_tax_id"].value is None and vendor["tax_id"].upper() in texts:
        out.append(Check("overlooked", False, "The page names the vendor's tax number, which was not picked up.", fields=["vendor_tax_id"]))
    if f["due_date"].value is None and f["issue_date"].value and ext.doc_type == "invoice":
        usual = (date.fromisoformat(f["issue_date"].value) + timedelta(days=vendor["terms_days"])).isoformat()
        if usual in _dates_on(doc, hints_for(vendor)):
            out.append(Check("overlooked", False, f"The page names {usual}, which would be the usual due date, but no due date was picked up.", fields=["due_date"]))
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


def order_of(ext: Extraction, vendor: dict | None, books: Books) -> tuple[list[order_book.Problem], list[dict[str, Any]]] | None:
    """The purchase order item by item, or None when the invoice names no order of this vendor."""
    number = (ext.fields["po_number"].value or "").upper()
    order = books.orders.get(number)
    if order is None or (vendor and order["vendor_id"] != vendor["id"]):
        return None
    earlier = [line for old in books.past if (old.po_number or "").upper() == number for line in old.lines]
    receipts = [r for r in books.receipts if r["po_number"] == number]
    return order_book.compare(order, receipts, earlier, billed_lines(ext), books.rules["price_tolerance"])


def billed_lines(ext: Extraction, ref: str = "") -> list[order_book.Billed]:
    zero = Decimal(0)
    return [order_book.Billed(line["description"].value or "", line["quantity"].number or zero, line["amount"].number or zero, line["unit_price"].number, f"lines.{i}", ref)
            for i, line in enumerate(ext.lines)]


def _order(ext: Extraction, vendor: dict | None, books: Books) -> list[Check]:
    number = ext.fields["po_number"].value
    if not number:
        return []
    order = books.orders.get(number.upper())
    if order is None:
        return [Check("purchase_order", False, f"Purchase order {number} does not exist.", fields=["po_number"])]
    if vendor and order["vendor_id"] != vendor["id"]:
        return [Check("purchase_order", False, f"Purchase order {number} was placed with another vendor.", fields=["po_number"])]
    out: list[Check] = []
    if order["currency"] != ext.fields["currency"].value:
        out.append(Check("purchase_order", False, f"Purchase order {number} is in {order['currency']}.", fields=["po_number", "currency"]))
    problems, _ = order_of(ext, vendor, books) or ([], [])
    grouped: dict[str, list[order_book.Problem]] = {}
    for problem in problems:
        grouped.setdefault(problem.code, []).append(problem)
    for code, found in grouped.items():
        more = f" And {len(found) - 3} more." if len(found) > 3 else ""
        out.append(Check(code, False, f"{number}: " + " ".join(p.message for p in found[:3]) + more, fields=[path for p in found for path in p.paths]))
    subtotal = ext.fields["subtotal"].number
    if subtotal is not None:
        before = sum((old.subtotal for old in books.past if (old.po_number or "").upper() == number.upper()), Decimal(0))
        before += sum((Decimal(x.get("billed", "0")) * Decimal(x["unit_price"]) for x in order["lines"]), Decimal(0))
        ordered = Decimal(order["net_total"])
        if before + subtotal - ordered > order_book.allowed(ordered, books.rules["price_tolerance"]):
            out.append(Check("order_total", False, f"{number}: {before + subtotal:,.2f} billed in all, {ordered:,.2f} ordered.", fields=["subtotal", "po_number"]))
    if not out:
        out.append(Check("purchase_order", True, f"Items, prices and quantities match purchase order {number} and what was received.", fields=["po_number"]))
    return out


def _size(ext: Extraction, rules: dict[str, Any]) -> list[Check]:
    """Above a certain amount a person looks at every invoice, however clean it is."""
    total, currency = ext.fields["total"].number, ext.fields["currency"].value
    limits = rules["passes_alone_up_to"]
    if total is None or not limits:
        return []
    limit = limits.get(currency)
    if limit is None:
        return [Check("large_amount", False, f"No limit is set for invoices in {currency or 'this currency'}, so a person has to look.", fields=["total"])]
    if abs(total) > Decimal(limit):
        return [Check("large_amount", False, f"Above {Decimal(limit):,.0f} {currency} an invoice never passes without a person.", fields=["total"])]
    return []


def accounts(coding: list[Suggestion]) -> list[Check]:
    """Whether every line has an account that people have used for it before, or chose now."""
    if not coding:
        return []
    paths = [f"lines.{i}.account" for i in range(len(coding))]
    empty = [i for i, x in enumerate(coding) if x.account is None]
    unsure = [i for i, x in enumerate(coding) if x.account is not None and not x.sure and not x.by]
    out = []
    if empty:
        out.append(Check("account_missing", False, f"{_lines(empty)} no account. {coding[empty[0]].why}", fields=[paths[i] for i in empty]))
    if unsure:
        out.append(Check("account_unsure", False, f"{_lines(unsure)} only a guess for an account. {coding[unsure[0]].why}", fields=[paths[i] for i in unsure]))
    if not out:
        out.append(Check("account", True, "Every line has an account that was used for it before or that a person chose.", fields=paths))
    return out


def _lines(places: list[int]) -> str:
    shown = ", ".join(str(i + 1) for i in places[:4]) + (f" and {len(places) - 4} more" if len(places) > 4 else "")
    return f"Line {shown} has" if len(places) == 1 else f"Lines {shown} have"


def route(checks: list[Check]) -> str:
    """Where the invoice goes. The extractor has no say in this."""
    failed = {c.level for c in checks if not c.ok}
    for level, status in (("duplicate", "duplicate"), ("high", "high_risk"), ("review", "needs_review")):
        if level in failed:
            return status
    return "ready"


__all__ = ["RULES", "Books", "Check", "Past", "Value", "accounts", "hints_for", "match_vendor", "order_of", "route", "run"]
