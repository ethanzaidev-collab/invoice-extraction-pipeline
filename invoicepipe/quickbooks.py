"""QuickBooks Online as a ledger: accepted invoices become bills, credit notes become vendor credits.

Written from Intuit's published schema (see tools/quickbooks_schema.py) and error descriptions.
It has been tested against those and against a stand-in, not against the real service.

Which account a line goes to is decided before, see coding.py. The setup file says which
account in QuickBooks stands for which of ours.

How amounts are booked: every invoice line, the discount, the shipping and each tax become an
expense line, so the bill's own sum is the invoice total. This fits companies that do not
reclaim purchase tax, as in the United States. Where VAT or GST is reclaimed, the tax lines
have to become tax codes, which depend on the company's own tax setup.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

from invoicepipe.export import LedgerError

HOSTS = {"sandbox": "https://sandbox-quickbooks.api.intuit.com", "production": "https://quickbooks.api.intuit.com"}
LONGEST_NUMBER = 21
LONGEST_DESCRIPTION = 4000
LONGEST_KEY = 50


@dataclass(frozen=True)
class QuickBooksSetup:
    """Which record in QuickBooks stands for which of ours. Read from a JSON file, see quickbooks.example.json."""

    company: str
    environment: str
    vendors: dict[str, str]
    accounts: dict[str, str]  # shipping, tax, discount and our account numbers -> account id
    minor_version: int = 75

    @classmethod
    def load(cls, path: str | Path) -> QuickBooksSetup:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            out = cls(str(data["company"]), data.get("environment", "sandbox"), dict(data["vendors"]), dict(data["accounts"]), int(data.get("minor_version", 75)))
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise SystemExit(f"The QuickBooks setup in {path} cannot be used: {error}") from error
        if out.environment not in HOSTS or not re.fullmatch(r"\d+", out.company):
            raise SystemExit("The QuickBooks setup needs a numeric company id and an environment of sandbox or production.")
        if missing := {"shipping", "tax", "discount"} - set(out.accounts):
            raise SystemExit(f"The QuickBooks setup names no account for {', '.join(sorted(missing))}.")
        return out


def _number(value: Decimal) -> float:
    """JSON has only one kind of number. Refuse an amount that would not survive the trip."""
    out = float(value)
    if Decimal(repr(out)) != value:
        raise LedgerError(f"The amount {value} is too large to be sent exactly.", only_this=True)
    return out


def to_quickbooks(bill: dict[str, Any], setup: QuickBooksSetup) -> tuple[str, dict[str, Any]]:
    """The entity and its body for an exported invoice record."""
    credit = bill["document_type"] == "credit_note"
    sign = -1 if credit else 1  # a vendor credit is written with positive amounts
    vendor = setup.vendors.get(bill["vendor_id"] or "")
    if not vendor:
        raise LedgerError(f"{bill['vendor_name']} has no QuickBooks vendor in the setup file.", only_this=True)
    number = bill["invoice_number"]
    if len(number) > LONGEST_NUMBER:
        raise LedgerError(f"QuickBooks takes numbers of up to {LONGEST_NUMBER} characters, and {number} is longer.", only_this=True)

    lines: list[dict[str, Any]] = []

    def add(account: str, amount: str | None, description: str) -> None:
        value = Decimal(amount or 0) * sign
        if value and account not in setup.accounts:
            raise LedgerError(f"Account {account or 'of a line'} has no QuickBooks account in the setup file.", only_this=True)
        if value:
            lines.append({"DetailType": "AccountBasedExpenseLineDetail", "Amount": _number(value), "Description": description[:LONGEST_DESCRIPTION],
                          "AccountBasedExpenseLineDetail": {"AccountRef": {"value": setup.accounts[account]}}})

    for line in bill["lines"]:
        # A person may have accepted a line without a quantity or a description.
        size = f" ({Decimal(line['quantity']) * sign:f} × {line['unit_price']})" if line["quantity"] and line["unit_price"] else ""
        add(line["account"] or "", line["amount"], (line["description"] or "No description") + size)
    if bill.get("discount"):
        add("discount", str(-Decimal(bill["discount"])), "Discount")
    add("shipping", bill.get("shipping"), "Shipping")
    for tax in bill["taxes"]:
        add("tax", tax["amount"], f"Tax {tax['rate']}%")
    if not bill["taxes"]:  # a tax amount that a person accepted without a rate
        add("tax", bill.get("tax_total"), "Tax")

    total = Decimal(bill["total"]) * sign
    if sum((Decimal(repr(x["Amount"])) for x in lines), Decimal(0)) != total:
        raise LedgerError(f"The lines of {number} do not add up to its total, so it was not sent.", only_this=True)
    body: dict[str, Any] = {
        "VendorRef": {"value": vendor}, "DocNumber": number, "TxnDate": bill["issue_date"], "CurrencyRef": {"value": bill["currency"]},
        "PrivateNote": f"Invoice pipeline {bill['reference']}", "Line": lines,
    }
    if not credit and bill.get("due_date"):
        body["DueDate"] = bill["due_date"]
    return ("VendorCredit" if credit else "Bill"), body


class QuickBooksLedger:
    def __init__(self, setup: QuickBooksSetup, token: str, client: httpx.Client | None = None):
        self.setup = setup
        self.token = token
        self.client = client or httpx.Client(base_url=HOSTS[setup.environment], timeout=30)

    @classmethod
    def from_environment(cls) -> QuickBooksLedger:
        path, token = os.environ.get("QUICKBOOKS_SETUP"), os.environ.get("QUICKBOOKS_ACCESS_TOKEN")
        if not path or not token:
            raise SystemExit("LEDGER=quickbooks needs QUICKBOOKS_SETUP and QUICKBOOKS_ACCESS_TOKEN.")
        return cls(QuickBooksSetup.load(path), token)

    def send(self, bill: dict[str, Any], key: str) -> str:
        entity, body = to_quickbooks(bill, self.setup)
        if len(key) > LONGEST_KEY:
            raise LedgerError("The export key is too long for QuickBooks.")
        try:
            answer = self.client.post(
                f"/v3/company/{self.setup.company}/{entity.lower()}", params={"minorversion": self.setup.minor_version, "requestid": key}, json=body,
                headers={"Authorization": f"Bearer {self.token}", "Accept": "application/json"})
        except httpx.HTTPError as error:
            raise LedgerError("QuickBooks did not answer. The next try sends the same request id, so nothing is booked twice.") from error
        if answer.status_code == 401:
            raise LedgerError("The QuickBooks sign-in has expired. Connect again and repeat the export.")
        if answer.status_code == 429 or answer.status_code >= 500:
            raise LedgerError("QuickBooks is busy or down. Repeat the export later.")
        try:
            data = answer.json()
        except ValueError as error:
            raise LedgerError(f"QuickBooks sent an answer that cannot be read ({answer.status_code}).") from error
        if fault := _fault(data):  # also possible with status 200
            raise LedgerError(f"QuickBooks refused {bill['invoice_number']}: {fault}", only_this=answer.status_code != 403)
        stored = data.get(entity) if isinstance(data, dict) else None
        if answer.status_code != 200 or not isinstance(stored, dict) or not stored.get("Id"):
            raise LedgerError(f"QuickBooks did not confirm {bill['invoice_number']} ({answer.status_code}).", only_this=True)
        total = stored.get("TotalAmt")
        if type(total) not in (int, float) or Decimal(str(total)) != abs(Decimal(bill["total"])):
            raise LedgerError(f"QuickBooks stored {bill['invoice_number']} with a total of {total} and not {bill['total']}. Check it there.", only_this=True)
        return f"{entity} {stored['Id']}"


def _fault(data: Any) -> str | None:
    if not isinstance(data, dict):
        return None
    fault = data.get("Fault") or data.get("fault")
    if not isinstance(fault, dict):
        return None
    errors = fault.get("Error") or fault.get("error") or []
    first = errors[0] if isinstance(errors, list) and errors and isinstance(errors[0], dict) else {}
    text = str(first.get("Detail") or first.get("Message") or first.get("message") or fault.get("type") or "no reason given")
    return re.sub(r"\s+", " ", text)[:200] + (f" (code {first['code']})" if first.get("code") else "")
