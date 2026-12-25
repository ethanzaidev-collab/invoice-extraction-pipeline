"""What can happen to an invoice, and who may make it happen.

    received -> reading -> ready | needs_review | high_risk | duplicate | failed
    needs_review, high_risk -> approved | rejected
    ready, approved -> exported (once per target, see export.py)

``ready`` means every check passed and no person was needed. The rules are here and not in
the web layer, so no other way in can go around them.
"""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from invoicepipe import audit, checks, values
from invoicepipe.config import Settings
from invoicepipe.db import Accepted, Edit, Export, Invoice, PurchaseOrder, User, Vendor, now
from invoicepipe.extract import Extracted, Extractor, ExtractorError
from invoicepipe.ground import FIELDS, LINE_FIELDS, MAX_LINES, TAX_FIELDS, Extraction, Value, canonical, ground
from invoicepipe.reader import Unreadable, sniff
from invoicepipe.sandbox import read_file
from invoicepipe.words import Document

PERMISSIONS: dict[str, frozenset[str]] = {
    "clerk": frozenset({"view", "upload"}),
    "reviewer": frozenset({"view", "upload", "edit", "approve"}),
    "manager": frozenset({"view", "upload", "edit", "approve", "approve_high_risk", "export", "delete", "audit"}),
    "auditor": frozenset({"view", "audit"}),
}
OPEN = ("needs_review", "high_risk")
BOOKABLE = ("ready", "approved")
NOTE_MINIMUM = 10
SYSTEM = "system"

_deciding = threading.Lock()
log = logging.getLogger(__name__)


class Refused(Exception):
    """The action is not allowed. The message says why, ``status`` is the HTTP code."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def need(user: User, permission: str) -> None:
    if permission not in PERMISSIONS.get(user.role, frozenset()):
        raise Refused("Your role does not allow this.", 403)


def safe_name(name: str) -> str:
    """A file name for display: the last part of the path, without control characters."""
    name = re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]", "", (name or "").replace("\\", "/").split("/")[-1]).strip()
    return name[:120] or "unnamed file"


class Service:
    def __init__(self, sessions: sessionmaker[Session], settings: Settings, extractor: Extractor):
        self.sessions = sessions
        self.settings = settings
        self.extractor = extractor

    def folder(self, invoice_id: int) -> Path:
        return self.settings.storage / f"{invoice_id:06d}"

    # Receiving

    def upload(self, user: User, filename: str, data: bytes) -> int:
        need(user, "upload")
        if len(data) > self.settings.max_file_mb * 1024 * 1024:
            raise Refused(f"The file is larger than {self.settings.max_file_mb} MB.", 413)
        kind = sniff(data)
        if kind is None:
            raise Refused("Only PDF, JPG and PNG files can be uploaded.", 415)
        with self.sessions.begin() as session:
            invoice = Invoice(uploaded_by=user.email, filename=safe_name(filename), sha256=hashlib.sha256(data).hexdigest())
            session.add(invoice)
            session.flush()
            folder = self.folder(invoice.id)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"original.{kind}").write_bytes(data)
            audit.write(session, user.email, "uploaded", invoice.ref, file=invoice.filename, bytes=len(data))
            return invoice.id

    def waiting(self) -> list[int]:
        with self.sessions() as session:
            return list(session.scalars(select(Invoice.id).where(Invoice.status.in_(("received", "reading"))).order_by(Invoice.id)))

    def process(self, invoice_id: int) -> str:
        """Read, extract, check and route one invoice."""
        return self.decide(invoice_id, self.read(invoice_id))

    def read(self, invoice_id: int) -> tuple[Document, Extracted] | str:
        """The slow half: open the file in the sandbox and ask the extractor. Returns an error text on failure."""
        with self.sessions.begin() as session:
            invoice = session.get(Invoice, invoice_id)
            if invoice is None or invoice.status not in ("received", "reading"):
                return "gone"
            invoice.status = "reading"
        folder = self.folder(invoice_id)
        source = next(iter(folder.glob("original.*")), None)
        if source is None:
            return "The uploaded file is missing."
        try:
            doc = read_file(source, folder, self.settings)
        except Unreadable as error:
            return str(error)
        try:
            return doc, self.extractor.extract(doc)
        except ExtractorError as error:
            return str(error)
        except Exception:  # an extractor may fail in any way; the invoice then goes to a person
            log.exception("extractor failed on invoice %s", invoice_id)
            return "The extractor stopped with an error."

    def decide(self, invoice_id: int, result: tuple[Document, Extracted] | str) -> str:
        """The careful half: ground the answer, run the checks, set the status."""
        if isinstance(result, str):
            return "gone" if result == "gone" else self._fail(invoice_id, result)
        doc, found = result
        with _deciding, self.sessions.begin() as session:
            invoice = session.get(Invoice, invoice_id)
            if invoice is None:
                return "gone"
            invoice.document, invoice.extractor, invoice.usage = doc.to_json(), self.extractor.name, found.usage or None
            invoice.error = None
            vendors = [v.data for v in session.scalars(select(Vendor).order_by(Vendor.id))]
            first = ground(found.answer, doc, masked=found.masked)
            vendor, _ = checks.match_vendor(first.fields["vendor_name"].value, first.fields["vendor_tax_id"].value, vendors)
            route = self._check(session, invoice, ground(found.answer, doc, checks.hints_for(vendor), found.masked))
            if route == "ready" and not self._accept(session, invoice):
                route = "duplicate"
            invoice.status = route
            failed = sorted({c["code"] for c in invoice.checks if not c["ok"]})
            audit.write(session, SYSTEM, "checked", invoice.ref, result=route, extractor=self.extractor.name, failed=failed, **found.usage)
            return route

    def work(self, stop: threading.Event, readers: int = 3) -> None:
        """Process whatever arrives until told to stop. Files are read side by side but decided in
        the order they came in, so the first copy of an invoice is always the original."""
        with ThreadPoolExecutor(readers, thread_name_prefix="read") as pool:
            while not stop.is_set():
                batch = self.waiting()
                if not batch:
                    stop.wait(0.4)
                    continue
                for invoice_id, result in zip(batch, pool.map(self.read, batch), strict=True):
                    try:
                        self.decide(invoice_id, result)
                    except Exception:
                        log.exception("could not decide invoice %s", invoice_id)
                        self._fail(invoice_id, "The invoice could not be checked.")

    def _fail(self, invoice_id: int, message: str) -> str:
        with self.sessions.begin() as session:
            invoice = session.get(Invoice, invoice_id)
            if invoice is None:
                return "gone"
            invoice.status, invoice.error = "failed", message[:400]
            audit.write(session, SYSTEM, "failed", invoice.ref, reason=message[:200])
        return "failed"

    def _check(self, session: Session, invoice: Invoice, extraction: Extraction) -> str:
        """Run all checks and copy the values that lists and searches need into columns."""
        doc = Document.from_json(invoice.document)
        fields = extraction.fields
        vendors = [v.data for v in session.scalars(select(Vendor).order_by(Vendor.id))]
        orders = {p.number: p.data for p in session.scalars(select(PurchaseOrder))}
        vendor, similar = checks.match_vendor(fields["vendor_name"].value, fields["vendor_tax_id"].value, vendors)
        past = [checks.Past(p.ref, p.vendor_id, p.number, p.issue_date, p.total, p.sha256) for p in session.scalars(
            select(Invoice).where(Invoice.id != invoice.id, Invoice.id < invoice.id, Invoice.status.not_in(("failed", "rejected", "duplicate"))).order_by(Invoice.id))]
        results = checks.run(extraction, doc, vendor, similar, orders, past, invoice.sha256, self.settings.today)
        invoice.extraction = extraction.to_json()
        invoice.checks = [c.to_json() for c in results]
        invoice.vendor_id = vendor["id"] if vendor else None
        invoice.number = (fields["invoice_number"].value or "")[:80] or None
        invoice.issue_date, invoice.total, invoice.currency = fields["issue_date"].value, fields["total"].value, fields["currency"].value
        return checks.route(results)

    def _accept(self, session: Session, invoice: Invoice) -> bool:
        """Reserve this vendor and number. False when another invoice already has them."""
        if not invoice.vendor_id or not invoice.number:
            return False
        try:
            with session.begin_nested():
                session.add(Accepted(vendor_id=invoice.vendor_id, number_key=values.normal_number(invoice.number)[:80], invoice_id=invoice.id))
        except IntegrityError:
            return False
        return True

    # Reviewing

    def _open(self, session: Session, invoice_id: int, version: int | None, also: tuple[str, ...] = ()) -> Invoice:
        invoice = session.get(Invoice, invoice_id, with_for_update=True)
        if invoice is None:
            raise Refused("There is no such invoice.", 404)
        if invoice.status not in (*OPEN, "duplicate", *also):
            raise Refused(f"This invoice is {invoice.status.replace('_', ' ')} and can no longer be changed.")
        if version is not None and version != invoice.version:
            raise Refused("Somebody else changed this invoice in the meantime. Reload it and look again.")
        return invoice

    def correct(self, user: User, invoice_id: int, path: str, value: str | None, version: int | None = None) -> None:
        """Change one value by hand, then check everything again."""
        need(user, "edit")
        with _deciding, self.sessions.begin() as session:
            invoice = self._open(session, invoice_id, version)
            extraction = Extraction.from_json(invoice.extraction)
            target = self._target(extraction, path)
            old = target.value
            text = values.clean(value or "")
            if text:
                known = next((v.data for v in session.scalars(select(Vendor)) if v.id == invoice.vendor_id), None)
                new, reason = canonical(target.kind, text, checks.hints_for(known))
                if new is None and target.kind == "money":
                    new = f"{number:.2f}" if (number := values.parse_quantity(text)) is not None else None
                if new is None and target.kind == "rate":
                    new = canonical("rate", text + "%")[0]
                if new is None:
                    raise Refused(f'"{text[:40]}" {reason}.', 422)
            elif path in checks.REQUIRED or path.startswith("lines."):
                raise Refused("This value cannot be empty.", 422)
            else:
                new = None
            if new == old and target.status in ("confirmed", "corrected"):
                return
            target.value, target.status, target.note = new, "corrected" if new is not None else "missing", f"Entered by {user.name}." if new is not None else ""
            session.add(Edit(invoice_id=invoice.id, user=user.email, path=path, old=old, new=new))
            route = self._check(session, invoice, extraction)
            # Correcting an invoice never approves it. It stays open until somebody decides.
            invoice.status = route if route != "ready" else "needs_review"
            invoice.version += 1
            audit.write(session, user.email, "corrected", invoice.ref, field=path, old=old, new=new)

    def change_rows(self, user: User, invoice_id: int, table: str, index: int | None, version: int | None = None) -> None:
        """Add an empty line or tax row at the end (no index), or remove the one with this index."""
        need(user, "edit")
        spec = {"lines": LINE_FIELDS, "taxes": TAX_FIELDS}.get(table)
        if spec is None:
            raise Refused("There is no such table.", 422)
        with _deciding, self.sessions.begin() as session:
            invoice = self._open(session, invoice_id, version)
            extraction = Extraction.from_json(invoice.extraction)
            rows = getattr(extraction, table)
            if index is None:
                if len(rows) >= MAX_LINES:
                    raise Refused("There are too many rows already.", 422)
                rows.append({name: Value(kind) for name, kind in spec.items()})
                path, old, new = f"{table}.{len(rows) - 1}", None, "added"
            else:
                if not 0 <= index < len(rows):
                    raise Refused("There is no such row.", 422)
                gone = rows.pop(index)
                path, old, new = f"{table}.{index}", "; ".join(x.value for x in gone.values() if x.value)[:300] or "empty", None
            session.add(Edit(invoice_id=invoice.id, user=user.email, path=path, old=old, new=new))
            route = self._check(session, invoice, extraction)
            invoice.status = route if route != "ready" else "needs_review"
            invoice.version += 1
            audit.write(session, user.email, "corrected", invoice.ref, field=path, old=old, new=new)

    def retry(self, user: User, invoice_id: int) -> None:
        """Read a file again that could not be processed, for example because the model was out of reach."""
        need(user, "upload")
        with self.sessions.begin() as session:
            invoice = session.get(Invoice, invoice_id, with_for_update=True)
            if invoice is None:
                raise Refused("There is no such invoice.", 404)
            if invoice.status != "failed":
                raise Refused("Only a file that could not be read can be tried again.")
            invoice.status, invoice.error = "received", None
            invoice.version += 1
            audit.write(session, user.email, "retried", invoice.ref)

    @staticmethod
    def _target(extraction: Extraction, path: str):
        parts = path.split(".")
        if len(parts) == 1 and path in FIELDS:
            return extraction.fields[path]
        if len(parts) == 3 and parts[1].isdigit() and (parts[0], parts[2]) in {*(("lines", k) for k in LINE_FIELDS), *(("taxes", k) for k in TAX_FIELDS)}:
            rows = getattr(extraction, parts[0])
            if int(parts[1]) < len(rows):
                return rows[int(parts[1])][parts[2]]
        raise Refused("There is no such field.", 422)

    def approve(self, user: User, invoice_id: int, note: str = "", version: int | None = None) -> None:
        need(user, "approve")
        note = values.clean(note)[:500]
        with _deciding, self.sessions.begin() as session:
            invoice = self._open(session, invoice_id, version)
            self._check(session, invoice, Extraction.from_json(invoice.extraction))  # other invoices may have arrived since
            failed = [c for c in invoice.checks if not c["ok"]]
            if any(c["level"] == "duplicate" for c in failed):
                raise Refused("A duplicate cannot be approved. If the invoice number was misread, correct it first.")
            if any(c["code"] == "required" for c in failed):
                raise Refused("A required value is still missing.")
            if any(c["level"] == "high" for c in failed):
                need(user, "approve_high_risk")
            if failed and len(note) < NOTE_MINIMUM:
                raise Refused("Not every check passed. Say in the note why the invoice is all right.", 422)
            if not self._accept(session, invoice):
                raise Refused("An invoice with this vendor and number was already accepted, or the vendor is not on file.")
            invoice.status, invoice.decided_by, invoice.decided_at, invoice.decision_note = "approved", user.email, now(), note or None
            invoice.version += 1
            audit.write(session, user.email, "approved", invoice.ref, note=note, despite=sorted({c["code"] for c in failed}))

    def reject(self, user: User, invoice_id: int, note: str, version: int | None = None) -> None:
        need(user, "approve")
        note = values.clean(note)[:500]
        if len(note) < 3:
            raise Refused("Say why the invoice is rejected.", 422)
        with self.sessions.begin() as session:
            invoice = self._open(session, invoice_id, version, also=("failed",))
            invoice.status, invoice.decided_by, invoice.decided_at, invoice.decision_note = "rejected", user.email, now(), note
            invoice.version += 1
            audit.write(session, user.email, "rejected", invoice.ref, note=note)

    def erase(self, user: User, invoice_id: int) -> None:
        """Remove an invoice with everything read from it. The log keeps that it existed, not what it said."""
        need(user, "delete")
        with self.sessions.begin() as session:
            invoice = session.get(Invoice, invoice_id, with_for_update=True)
            if invoice is None:
                raise Refused("There is no such invoice.", 404)
            if invoice.status == "reading":
                raise Refused("The file is being read. Try again in a moment.")
            if session.scalar(select(func.count()).select_from(Export).where(Export.invoice_id == invoice_id, Export.target == "ledger")):
                raise Refused("This invoice was sent to the ledger and has to be kept.")
            ref = invoice.ref
            for table in (Edit, Export, Accepted):
                session.execute(delete(table).where(table.invoice_id == invoice_id))
            session.delete(invoice)
            audit.write(session, user.email, "erased", ref)
        shutil.rmtree(self.folder(invoice_id), ignore_errors=True)


def summary(invoice: Invoice, exported: list[str]) -> dict[str, Any]:
    failed = [c for c in invoice.checks or [] if not c["ok"]]
    vendor = (invoice.extraction or {}).get("fields", {}).get("vendor_name", {}).get("value")
    worst = sorted(failed, key=lambda c: {"duplicate": 0, "high": 1}.get(c["level"], 2))
    return {"id": invoice.id, "ref": invoice.ref, "filename": invoice.filename, "created_at": invoice.created_at, "status": invoice.status,
            "vendor": vendor, "number": invoice.number, "issue_date": invoice.issue_date, "total": invoice.total, "currency": invoice.currency,
            "doc_type": (invoice.extraction or {}).get("doc_type"), "reason": worst[0]["message"] if worst else invoice.error, "open_checks": len(failed),
            "scanned": any(p["source"] == "ocr" for p in (invoice.document or {}).get("pages", [])), "exported": exported}
