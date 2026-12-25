"""Electronic invoices: XRechnung and other EN 16931 files, alone or inside a PDF (ZUGFeRD, Factur-X).

The sender has written down every value in a fixed form, so nothing has to be recognised and
no model is asked. Two things still have to be done. The figures are checked like those of
any other invoice. And where the data travels inside a PDF, the page people look at must say
the same. In Germany the data counts and not the page, so a page that shows one account and
data that names another is how a payment would be led astray.

An XML file has no page. One is drawn from the data, so that a reviewer has something to look
at and every value has a place.

This module runs in the worker process, see ``sandbox.py``. A file with a document type
declaration is refused, which rules out entity tricks and outside references.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from xml.parsers import expat

from invoicepipe.words import Word

MOST_BYTES = 5 * 1024 * 1024
MOST_ELEMENTS = 60_000
ATTACHMENTS = {"factur-x.xml", "zugferd-invoice.xml", "xrechnung.xml"}
CREDIT = {"381", "383", "396", "532"}
INVOICE = {"326", "380", "384", "386", "389", "393", "751", "877"}
CENT = Decimal("0.01")
FONT = Path(__file__).parent / "fonts" / "atkinson-hyperlegible-next-latin-wght-normal.woff2"


class NotAnEInvoice(Exception):
    """The message is shown to the user."""


def is_xml(data: bytes) -> bool:
    return data[:1024].removeprefix(b"\xef\xbb\xbf").lstrip().startswith((b"<?xml", b"<Invoice", b"<CreditNote", b"<rsm:CrossIndustryInvoice", b"<ubl:"))


def _tree(data: bytes) -> ET.Element:
    if len(data) > MOST_BYTES:
        raise NotAnEInvoice("The XML file is too large for an invoice.")
    count = 0

    def refuse(*_: Any) -> None:
        raise NotAnEInvoice("The XML file declares a document type. E-invoices never do, so it was not opened.")

    def element(*_: Any) -> None:
        nonlocal count
        count += 1
        if count > MOST_ELEMENTS:
            raise NotAnEInvoice("The XML file is too large for an invoice.")

    first = expat.ParserCreate()
    first.StartDoctypeDeclHandler = first.EntityDeclHandler = refuse
    first.StartElementHandler = element
    try:
        first.Parse(data, True)
        return ET.fromstring(data)  # noqa: S314 - no document type, no entities, see above
    except (expat.ExpatError, ET.ParseError, LookupError, ValueError) as error:
        raise NotAnEInvoice("The XML file is damaged and cannot be read.") from error


def _name(element: ET.Element) -> str:
    return element.tag.rpartition("}")[2]


class _Node:
    """Walks by local names, so the prefixes a sender uses do not matter."""

    def __init__(self, element: ET.Element | None):
        self.element = element

    def all(self, path: str) -> list[_Node]:
        found = [self.element] if self.element is not None else []
        for step in path.split("/"):
            found = [child for parent in found for child in parent if _name(child) == step]
        return [_Node(x) for x in found]

    def one(self, path: str) -> _Node:
        found = self.all(path)
        return found[0] if found else _Node(None)

    def text(self, path: str = "") -> str:
        node = self.one(path) if path else self
        return re.sub(r"\s+", " ", node.element.text or "").strip()[:300] if node.element is not None else ""

    def attribute(self, name: str) -> str:
        return self.element.get(name, "") if self.element is not None else ""


class _Reader:
    """Turns text into the canonical values used everywhere else, and keeps what it could not turn."""

    def __init__(self, credit: bool):
        self.sign = -1 if credit else 1
        self.problems: list[str] = []

    def number(self, text: str, what: str) -> Decimal | None:
        if not text:
            return None
        if not re.fullmatch(r"[+-]?\d{1,15}(\.\d{1,10})?", text):
            self.problems.append(f"The {what} is not a number.")
            return None
        try:
            return Decimal(text)
        except InvalidOperation:  # pragma: no cover - the pattern allows none
            return None

    def money(self, text: str, what: str, signed: bool = True) -> str | None:
        value = self.number(text, what)
        if value is None:
            return None
        if value != value.quantize(CENT):
            self.problems.append(f"The {what} has more than two decimals.")
        return f"{(value * (self.sign if signed else 1)).quantize(CENT) or Decimal(0):.2f}"  # never -0.00

    def date(self, text: str, what: str) -> str | None:
        if not text:
            return None
        found = re.fullmatch(r"(\d{4})-?(\d{2})-?(\d{2})", text[:10])
        try:
            return date(*map(int, found.groups())).isoformat() if found else None
        except ValueError:
            self.problems.append(f"The {what} is not a date.")
            return None

    def line(self, i: int, description: str, quantity: str, price: str, base: str, rate: str, amount: str) -> dict[str, str | None]:
        many = self.number(quantity, f"quantity of line {i}")
        each, per = self.number(price, f"price of line {i}"), self.number(base, f"price unit of line {i}") or Decimal(1)
        if each is not None:
            each /= per
        return {
            "description": description or None, "quantity": _plain(many * self.sign) if many is not None else None,
            "unit_price": self.money(_plain(each), f"price of line {i}", signed=False) if each is not None else None,
            "tax_rate": self.rate(rate), "amount": self.money(amount, f"amount of line {i}"),
        }

    def rate(self, text: str) -> str | None:
        value = self.number(text, "tax rate")
        return _plain(value) if value is not None else None


def _plain(value: Decimal) -> str:
    return f"{value.normalize():f}" if value else "0"


def parse(data: bytes) -> dict[str, Any]:
    """The invoice in an EN 16931 file: UBL or CII, any profile. Raises ``NotAnEInvoice``."""
    root = _Node(_tree(data))
    kind = _name(root.element) if root.element is not None else ""
    if kind == "CrossIndustryInvoice":
        out = _cii(root)
    elif kind in ("Invoice", "CreditNote"):
        out = _ubl(root, kind == "CreditNote")
    else:
        raise NotAnEInvoice("This XML file is not an e-invoice in the European standard form.")
    f = out["fields"]
    if not f["invoice_number"] and not f["total"]:
        raise NotAnEInvoice("This XML file is not an e-invoice in the European standard form.")
    f["bank_account"] = out["accounts"][0] if out["accounts"] else None
    for name in ("discount", "shipping"):
        if f[name] and Decimal(f[name]) == 0:
            f[name] = None
    if len(out["accounts"]) > 1:
        out["problems"].append("The data names more than one bank account.")
    return out


def _common(code: str, credit: bool, form: str, profile: str) -> tuple[_Reader, dict[str, Any]]:
    read = _Reader(credit)
    if code and code not in CREDIT | INVOICE:
        read.problems.append(f"Document type {code[:10]} is not an invoice or a credit note.")
    return read, {"format": form, "profile": profile[:120], "doc_type": "credit_note" if credit else "invoice", "problems": read.problems}


def _paid(read: _Reader, total: str, prepaid: str, payable: str) -> None:
    paid, due, all_ = (read.number(x, "total") for x in (prepaid, payable, total))
    if paid:
        read.problems.append(f"{paid:,.2f} of the total was paid in advance.")
    elif due is not None and all_ is not None and due != all_:
        read.problems.append(f"The amount to pay, {due:,.2f}, is not the total.")


def _cii(root: _Node) -> dict[str, Any]:
    head, trade = root.one("ExchangedDocument"), root.one("SupplyChainTradeTransaction")
    agreed, settled = trade.one("ApplicableHeaderTradeAgreement"), trade.one("ApplicableHeaderTradeSettlement")
    code = head.text("TypeCode")
    read, out = _common(code, code in CREDIT, "CII", root.text("ExchangedDocumentContext/GuidelineSpecifiedDocumentContextParameter/ID"))
    sums = settled.one("SpecifiedTradeSettlementHeaderMonetarySummation")
    seller = agreed.one("SellerTradeParty")
    registrations = {x.attribute("schemeID"): x.text() for x in seller.all("SpecifiedTaxRegistration/ID")}
    currency = settled.text("InvoiceCurrencyCode")
    taxes = [x for x in sums.all("TaxTotalAmount") if x.attribute("currencyID") in ("", currency)]
    terms = settled.one("SpecifiedTradePaymentTerms")
    out["fields"] = {
        "vendor_name": seller.text("Name") or None, "vendor_tax_id": registrations.get("VA") or registrations.get("FC") or None,
        "invoice_number": head.text("ID") or None, "issue_date": read.date(head.text("IssueDateTime/DateTimeString"), "issue date"),
        "due_date": read.date(terms.text("DueDateDateTime/DateTimeString"), "due date"), "currency": currency or None,
        "po_number": agreed.text("BuyerOrderReferencedDocument/IssuerAssignedID") or None,
        "subtotal": read.money(sums.text("LineTotalAmount"), "sum of the lines"), "discount": read.money(sums.text("AllowanceTotalAmount"), "discount"),
        "shipping": read.money(sums.text("ChargeTotalAmount"), "sum of charges"), "tax_total": read.money(taxes[0].text() if taxes else "", "total tax"),
        "total": read.money(sums.text("GrandTotalAmount"), "total"),
    }
    out["accounts"] = _accounts(x.text("PayeePartyCreditorFinancialAccount/IBANID") or x.text("PayeePartyCreditorFinancialAccount/ProprietaryID") for x in settled.all("SpecifiedTradeSettlementPaymentMeans"))
    out["taxes"] = [{"rate": read.rate(x.text("RateApplicablePercent") or "0"), "base": read.money(x.text("BasisAmount"), "amount taxed"), "amount": read.money(x.text("CalculatedAmount"), "tax")}
                    for x in settled.all("ApplicableTradeTax")]
    out["lines"] = [read.line(
        i, x.text("SpecifiedTradeProduct/Name"), x.text("SpecifiedLineTradeDelivery/BilledQuantity"), x.text("SpecifiedLineTradeAgreement/NetPriceProductTradePrice/ChargeAmount"),
        x.text("SpecifiedLineTradeAgreement/NetPriceProductTradePrice/BasisQuantity"), x.text("SpecifiedLineTradeSettlement/ApplicableTradeTax/RateApplicablePercent"),
        x.text("SpecifiedLineTradeSettlement/SpecifiedTradeSettlementLineMonetarySummation/LineTotalAmount"),
    ) for i, x in enumerate(trade.all("IncludedSupplyChainTradeLineItem"), 1)]
    out["buyer"], out["notes"] = agreed.text("BuyerTradeParty/Name"), [x.text("Content") for x in head.all("IncludedNote")][:5]
    _paid(read, sums.text("GrandTotalAmount"), sums.text("TotalPrepaidAmount"), sums.text("DuePayableAmount"))
    return out


def _ubl(root: _Node, credit: bool) -> dict[str, Any]:
    code = root.text("CreditNoteTypeCode") if credit else root.text("InvoiceTypeCode")
    read, out = _common(code, credit or code in CREDIT, "UBL", root.text("CustomizationID"))
    seller, sums = root.one("AccountingSupplierParty/Party"), root.one("LegalMonetaryTotal")
    currency = root.text("DocumentCurrencyCode")
    totals = [x for x in root.all("TaxTotal") if x.one("TaxAmount").attribute("currencyID") in ("", currency)][:1]
    out["fields"] = {
        "vendor_name": seller.text("PartyLegalEntity/RegistrationName") or seller.text("PartyName/Name") or None, "vendor_tax_id": seller.text("PartyTaxScheme/CompanyID") or None,
        "invoice_number": root.text("ID") or None, "issue_date": read.date(root.text("IssueDate"), "issue date"),
        "due_date": read.date(root.text("DueDate") or root.text("PaymentMeans/PaymentDueDate"), "due date"), "currency": currency or None,
        "po_number": root.text("OrderReference/ID") or None,
        "subtotal": read.money(sums.text("LineExtensionAmount"), "sum of the lines"), "discount": read.money(sums.text("AllowanceTotalAmount"), "discount"),
        "shipping": read.money(sums.text("ChargeTotalAmount"), "sum of charges"), "tax_total": read.money(totals[0].text("TaxAmount") if totals else "", "total tax"),
        "total": read.money(sums.text("TaxInclusiveAmount"), "total"),
    }
    out["accounts"] = _accounts(x.text("PayeeFinancialAccount/ID") for x in root.all("PaymentMeans"))
    out["taxes"] = [{"rate": read.rate(x.text("TaxCategory/Percent") or "0"), "base": read.money(x.text("TaxableAmount"), "amount taxed"), "amount": read.money(x.text("TaxAmount"), "tax")}
                    for total in totals for x in total.all("TaxSubtotal")]
    row, many = ("CreditNoteLine", "CreditedQuantity") if credit else ("InvoiceLine", "InvoicedQuantity")
    out["lines"] = [read.line(i, x.text("Item/Name"), x.text(many), x.text("Price/PriceAmount"), x.text("Price/BaseQuantity"), x.text("Item/ClassifiedTaxCategory/Percent"), x.text("LineExtensionAmount"))
                    for i, x in enumerate(root.all(row), 1)]
    out["buyer"] = root.text("AccountingCustomerParty/Party/PartyLegalEntity/RegistrationName") or root.text("AccountingCustomerParty/Party/PartyName/Name")
    out["notes"] = [x.text() for x in root.all("Note")][:5]
    _paid(read, sums.text("TaxInclusiveAmount"), sums.text("PrepaidAmount"), sums.text("PayableAmount"))
    return out


def _accounts(found: Any) -> list[str]:
    return list(dict.fromkeys(re.sub(r"\s", "", x).upper() for x in found if x))


# A page for a file that has none

TITLES = {"invoice": "Invoice", "credit_note": "Credit note"}
HEAD = (
    ("invoice_number", "Number"), ("issue_date", "Issued"), ("due_date", "Due"), ("vendor_name", "From"), ("vendor_tax_id", "Tax number of the sender"),
    ("po_number", "Purchase order"), ("currency", "Currency"),
)
SUMS = (("subtotal", "Sum of the lines"), ("discount", "Discount"), ("shipping", "Charges"), ("tax_total", "Total tax"), ("total", "Total"))
WIDTH, HEIGHT = 595.0, 842.0  # A4 in points
SCALE = 170 / 72


def shown(name: str, value: str) -> str:
    """How a value is written on the drawn page. The parsers read each form back to the same value."""
    if name == "bank_account":
        return " ".join(value[i : i + 4] for i in range(0, len(value), 4))
    if name in ("tax_rate", "rate"):
        return f"{value}%"
    if name == "quantity":  # 1.125 alone could be read as a thousand and something
        return f"{value}0" if re.search(r"\.\d{3}$", value) else value
    if name in ("subtotal", "discount", "shipping", "tax_total", "total", "unit_price", "amount", "base"):
        return f"{Decimal(value):,.2f}"
    return value


def draw(data: dict[str, Any]) -> tuple[list[Any], list[Word], dict[str, list[Word]]]:
    """Pages drawn from the data: pictures, words with positions, and the words of each value."""
    from PIL import Image, ImageDraw, ImageFont

    pictures: list[Any] = []
    words: list[Word] = []
    places: dict[str, list[Word]] = {}
    fonts = {}
    pen: Any = None
    y = HEIGHT

    def font(size: float, weight: int) -> Any:
        if (size, weight) not in fonts:
            made = ImageFont.truetype(str(FONT), round(size * SCALE))
            made.set_variation_by_axes([weight])
            fonts[size, weight] = made
        return fonts[size, weight]

    def room(points: float) -> None:
        nonlocal pen, y
        if y + points > HEIGHT - 45:
            pictures.append(Image.new("RGB", (round(WIDTH * SCALE), round(HEIGHT * SCALE)), "white"))
            pen, y = ImageDraw.Draw(pictures[-1]), 45.0

    def write(x: float, text: str, size: float = 10, weight: int = 400, colour: str = "#22373f", right: bool = False, path: str = "", limit: float = 0) -> int:
        """Write at x (points), or up to x when ``right``. Wraps at ``limit``. Returns the number of lines."""
        face, lines, row = font(size, weight), 1, 0
        gap = face.getlength(" ")
        left = x * SCALE - (face.getlength(text) if right else 0)
        at = left
        for token in text.split():
            width = face.getlength(token)
            if limit and at > left and at + width > left + limit * SCALE:
                at, row, lines = left, row + 1, lines + 1
            top = (y + row * size * 1.35) * SCALE
            pen.text((at, top), token, font=face, fill=colour)
            word = Word(0, len(pictures) - 1, token, at / (WIDTH * SCALE), top / (HEIGHT * SCALE), (at + width) / (WIDTH * SCALE), (top + size * 1.2 * SCALE) / (HEIGHT * SCALE))
            words.append(word)
            if path:
                places.setdefault(path, []).append(word)
            at += width + gap
        return lines

    def rule() -> None:
        pen.line([(45 * SCALE, (y - 3) * SCALE), ((WIDTH - 45) * SCALE, (y - 3) * SCALE)], fill="#b7c3c2", width=2)

    room(200)
    soft = "#4d6066"
    write(45, TITLES[data["doc_type"]], 20, 700)
    y += 30
    y += 13 * write(45, "This page was drawn from the e-invoice data. The file itself has no layout.", 9, colour=soft)
    y += 12
    fields = data["fields"]
    for name, label in HEAD:
        if fields.get(name):
            write(45, label, colour=soft)
            y += 16 * write(210, shown(name, fields[name]), path=name, limit=330)
    for i, account in enumerate(data["accounts"]):
        write(45, "Pay to", colour=soft)
        y += 16 * write(210, shown("bank_account", account), path="" if i else "bank_account", limit=330)
    if data.get("buyer"):
        write(45, "To", colour=soft)
        y += 16 * write(210, data["buyer"], limit=330)
    for note in data.get("notes", []):
        if note:
            write(45, "Note", colour=soft)
            y += 14 * write(210, note, 9, limit=330)
    y += 14

    columns = (("quantity", "Quantity", 330), ("unit_price", "Price", 400), ("tax_rate", "Tax", 450), ("amount", "Amount", WIDTH - 45))
    if data["lines"]:
        room(40)
        write(45, "Item", colour=soft)
        for _, label, x in columns:
            write(x, label, colour=soft, right=True)
        y += 18
        rule()
    for i, line in enumerate(data["lines"]):
        room(30)
        for name, _, x in columns:
            if line[name] is not None:
                write(x, shown(name, line[name]), right=True, path=f"lines.{i}.{name}")
        y += 6 + 13.5 * (write(45, line["description"], path=f"lines.{i}.description", limit=235) if line["description"] else 1)
    y += 6
    room(30 + 17 * (len(SUMS) + len(data["taxes"])))
    rule()
    for name, label in SUMS:
        if name == "tax_total":
            for i, tax in enumerate(data["taxes"]):
                write(300, "Tax", colour=soft)
                if tax["rate"] is not None:
                    write(325, shown("rate", tax["rate"]), path=f"taxes.{i}.rate")
                if tax["base"] is not None:
                    write(365, "on", colour=soft)
                    write(382, shown("base", tax["base"]), path=f"taxes.{i}.base")
                if tax["amount"] is not None:
                    write(WIDTH - 45, shown("amount", tax["amount"]), right=True, path=f"taxes.{i}.amount")
                y += 17
        if fields.get(name):
            weight = 700 if name == "total" else 400
            write(300, label, weight=weight, colour=soft if weight == 400 else "#22373f")
            write(WIDTH - 45, shown(name, fields[name]), weight=weight, right=True, path=name)
            y += 17
    return pictures, words, places
