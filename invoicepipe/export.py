"""Sending accepted invoices on, once.

An export is recorded before anything is sent, under a key that never changes for the same
invoice and target. If the connection drops after the ledger stored the bill, the next try
sends the same key and the ledger answers with the bill it already has.

A file can be made again from the log, which names the invoices that were in it.
"""

from __future__ import annotations

import csv
import io
import json
from decimal import Decimal
from typing import Any, Protocol

import httpx
from sqlalchemy import select

from invoicepipe import audit
from invoicepipe.config import Settings
from invoicepipe.db import Audit, Export, Invoice, User, now
from invoicepipe.ground import Extraction
from invoicepipe.service import BOOKABLE, Refused, Service, need

FILE_TARGETS = ("csv", "json")


def record(invoice: Invoice) -> dict[str, Any]:
    """An accepted invoice as plain data, with exact amounts as text."""
    ext = Extraction.from_json(invoice.extraction)
    fields = {name: x.value for name, x in ext.fields.items()}
    return {
        "reference": invoice.ref, "vendor_id": invoice.vendor_id, "document_type": ext.doc_type, **fields,
        # The sum of the tax rows. Where a person accepted a tax amount without a rate, there are none, and the printed amount stands.
        "tax_total": f"{sum(taxes, Decimal(0)):.2f}" if (taxes := [t["amount"].number for t in ext.taxes if t["amount"].number is not None]) else fields["tax_total"] or "0.00",
        "lines": [{**{name: x.value for name, x in line.items()}, "account": code["account"]} for line, code in zip(ext.lines, invoice.coding or [], strict=True)],
        "taxes": [{name: x.value for name, x in tax.items()} for tax in ext.taxes],
        "accepted_by": invoice.decided_by or "all checks passed", "accepted_at": invoice.decided_at,
    }


class LedgerError(Exception):
    """The ledger did not take a bill.

    ``refused`` says that the ledger certainly does not hold it after this try: it said no, or the
    bill was never sent. ``only_this`` says that the fault lies with this one bill, so the next can
    be tried. A refusal is always of that kind.
    """

    def __init__(self, message: str, only_this: bool = False, refused: bool = False):
        super().__init__(message)
        self.only_this, self.refused = only_this or refused, refused


class Ledger(Protocol):
    def send(self, bill: dict[str, Any], key: str) -> str:
        """Store a bill and return its id there. The same key must never create a second bill."""


class DemoLedger:
    """The bundled stand-in for an accounting system (``invoicepipe/ledger_app.py``)."""

    def __init__(self, url: str, client: httpx.Client | None = None):
        self.client = client or httpx.Client(base_url=url, timeout=10)

    def send(self, bill: dict[str, Any], key: str) -> str:
        try:
            answer = self.client.post("/api/bills", json=bill, headers={"Idempotency-Key": key})
        except httpx.HTTPError as error:
            raise LedgerError("The ledger did not answer.") from error
        if answer.status_code not in (200, 201):
            raise LedgerError(f"The ledger refused {bill.get('invoice_number')} ({answer.status_code}).", refused=400 <= answer.status_code < 500 and answer.status_code not in (401, 403, 429))
        return str(answer.json()["id"])


def get_ledger(settings: Settings) -> Ledger:
    if settings.ledger == "quickbooks":
        from invoicepipe.quickbooks import QuickBooksLedger

        return QuickBooksLedger.from_environment()
    if settings.ledger != "demo":
        raise SystemExit(f"LEDGER is {settings.ledger!r}. Use demo or quickbooks.")
    return DemoLedger(settings.ledger_url)


def _cell(value: Any) -> str:
    """A spreadsheet runs text that starts with =, +, - or @ as a formula. A leading apostrophe stops that."""
    text = "" if value is None else str(value)
    try:
        Decimal(text)
        return text
    except ArithmeticError:
        return "'" + text if text[:1] in "=+-@\t\r" and text else text


COLUMNS = ("reference", "vendor_id", "vendor_name", "vendor_tax_id", "document_type", "invoice_number", "issue_date", "due_date", "po_number",
           "currency", "subtotal", "discount", "shipping", "tax_total", "total", "accounts", "bank_account", "accepted_by", "accepted_at")


def by_account(lines: list[dict[str, Any]]) -> str:
    """The net amount of each account, such as "5010 1240.00, 6100 24.00"."""
    sums: dict[str, Decimal] = {}
    for line in lines:
        sums[line["account"] or "none"] = sums.get(line["account"] or "none", Decimal(0)) + Decimal(line["amount"] or 0)
    return ", ".join(f"{account} {amount:.2f}" for account, amount in sorted(sums.items()))


def to_csv(rows: list[dict[str, Any]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    for row in rows:
        writer.writerow([_cell(by_account(row.get("lines", [])) if c == "accounts" else row.get(c)) for c in COLUMNS])
    return out.getvalue()


def export_file(service: Service, user: User, target: str) -> tuple[str, int]:
    """Everything accepted and not yet exported in this form, as one file."""
    need(user, "export")
    if target not in FILE_TARGETS:
        raise Refused("There is no such export.", 404)
    with service.sessions.begin() as session:
        done = select(Export.invoice_id).where(Export.target == target)
        invoices = list(session.scalars(select(Invoice).where(Invoice.status.in_(BOOKABLE), Invoice.id.not_in(done)).order_by(Invoice.id).with_for_update()))
        rows = [record(x) for x in invoices]
        for invoice in invoices:
            session.add(Export(invoice_id=invoice.id, target=target, key=f"{invoice.ref}:{target}", user=user.email, state="done"))
        if rows:
            audit.write(session, user.email, "exported", None, target=target, invoices=[x.ref for x in invoices])
    return (to_csv(rows) if target == "csv" else json.dumps(rows, ensure_ascii=False, indent=1)), len(rows)


def send_to_ledger(service: Service, user: User, ledger: Ledger) -> dict[str, Any]:
    """Send every accepted invoice that the ledger does not have yet."""
    need(user, "export")
    with service.sessions.begin() as session:
        known = select(Export.invoice_id).where(Export.target == "ledger")
        for invoice in session.scalars(select(Invoice).where(Invoice.status.in_(BOOKABLE), Invoice.id.not_in(known)).order_by(Invoice.id).with_for_update()):
            session.add(Export(invoice_id=invoice.id, target="ledger", key=f"invoicepipe-{invoice.ref}-{invoice.sha256[:16]}", user=user.email, state="queued"))
    with service.sessions() as session:
        waiting = list(session.scalars(select(Export.id).where(Export.target == "ledger", Export.state != "done").order_by(Export.id)))
    sent, problems, left = [], [], len(waiting)
    for number in waiting:
        with service.sessions.begin() as session:
            stored = session.get(Export, number, with_for_update=True)
            if stored is None or stored.state == "done":  # taken back, or sent by somebody else in the meantime
                left -= 1
                continue
            # From here on the ledger may hold the bill, whatever happens to this process.
            before, stored.state, key = stored.state, "sending", stored.key
            invoice = session.get(Invoice, stored.invoice_id)
            bill, ref = record(invoice), invoice.ref
        try:
            remote = ledger.send(bill, key)
        except LedgerError as error:
            problems.append(str(error))
            if error.refused and before != "sending":  # no earlier try is unaccounted for, so the ledger does not hold it
                with service.sessions.begin() as session:
                    session.get(Export, number, with_for_update=True).state = "refused"
                    if before != "refused":
                        audit.write(session, user.email, "not taken by the ledger", ref, reason=str(error)[:300])
            if error.only_this:  # one bill that the ledger cannot take must not hold up all that come after it
                continue
            break
        with service.sessions.begin() as session:
            stored = session.get(Export, number, with_for_update=True)
            stored.state, stored.remote_id, stored.at = "done", remote, now()
            audit.write(session, user.email, "exported", ref, target="ledger", bill=remote)
            sent.append(ref)
    problem = problems[0] + (f" And {len(problems) - 1} more of that kind." if len(problems) > 1 else "") if problems else None
    return {"sent": sent, "waiting": left - len(sent), "problem": problem}


def earlier_files(service: Service, user: User, most: int = 20) -> list[dict[str, Any]]:
    """The files that were handed out, newest first."""
    need(user, "export")
    with service.sessions() as session:
        entries = session.scalars(select(Audit).where(Audit.action == "exported", Audit.invoice_ref.is_(None)).order_by(Audit.id.desc()).limit(most))
        names = {u.email: u.name for u in session.scalars(select(User))}
        return [{"id": e.id, "target": e.detail.get("target"), "at": e.at, "by": names.get(e.user, e.user), "invoices": len(e.detail.get("invoices") or [])}
                for e in entries if e.detail.get("target") in FILE_TARGETS]


def file_again(service: Service, user: User, entry_id: int) -> tuple[str, int, str]:
    """An earlier file once more, for when the download was lost: content, number of invoices, kind of file.

    An invoice in a file is closed and has to be kept, so the file comes out as it was.
    """
    need(user, "export")
    with service.sessions.begin() as session:
        entry = session.get(Audit, entry_id)
        if entry is None or entry.action != "exported" or entry.invoice_ref is not None or entry.detail.get("target") not in FILE_TARGETS:
            raise Refused("There is no such file.", 404)
        target, refs = entry.detail["target"], [str(ref) for ref in entry.detail.get("invoices") or []]
        numbers = [int(ref[2:]) for ref in refs if ref[:2] == "R-" and ref[2:].isdigit()]
        invoices = list(session.scalars(select(Invoice).where(Invoice.id.in_(numbers), Invoice.status.in_(BOOKABLE)).order_by(Invoice.id)))
        if len(invoices) != len(refs):
            raise Refused("Not every invoice of this file is still there, so it cannot be made again.")
        rows = [record(x) for x in invoices]
        audit.write(session, user.email, "exported again", None, target=target, file=entry.id, invoices=refs)
    return (to_csv(rows) if target == "csv" else json.dumps(rows, ensure_ascii=False, indent=1)), len(rows), target
