"""What can happen to an invoice, and who may make it happen.

    received -> reading -> ready | needs_review | high_risk | duplicate | failed | split
    needs_review, high_risk -> approved | rejected
    ready, approved -> exported (once per target, see export.py)

``ready`` means every check passed and no person was needed. ``split`` is a file that held
several invoices: each of them went back to ``received`` as an invoice of its own. The rules
are here and not in the web layer, so no other way in can go around them.
"""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from invoicepipe import audit, checks, coding, kinds, values
from invoicepipe.config import Settings
from invoicepipe.db import Accepted, Account, Booked, Edit, Export, GoodsReceipt, Invoice, PurchaseOrder, Rules, User, Vendor, now
from invoicepipe.extract import Extracted, Extractor, ExtractorError, structured
from invoicepipe.figures import title
from invoicepipe.ground import FIELDS, LINE_FIELDS, MAX_LINES, TAX_FIELDS, Extraction, Value, canonical, ground
from invoicepipe.orders import key
from invoicepipe.reader import Unreadable, sniff
from invoicepipe.sandbox import read_file, split_file
from invoicepipe.words import Document

PERMISSIONS: dict[str, frozenset[str]] = {
    "clerk": frozenset({"view", "upload"}),
    "reviewer": frozenset({"view", "upload", "edit", "approve"}),
    "manager": frozenset({"view", "upload", "edit", "approve", "approve_high_risk", "take_back", "export", "delete", "audit"}),
    "auditor": frozenset({"view", "audit"}),
}
OPEN = ("needs_review", "high_risk")
BOOKABLE = ("ready", "approved")
VOID = ("failed", "rejected", "duplicate")  # these no longer count as received
# A person who looks at the invoice settles these. Everything else needs a written reason.
SETTLED_BY_LOOKING = ("account_unsure", "large_amount")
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
            raise Refused("Only PDF, JPG, PNG and e-invoice XML files can be uploaded.", 415)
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
        try:
            return self._read(invoice_id)
        except Exception:  # a full disk, a database that is busy: this file fails, the others go on
            log.exception("could not read invoice %s", invoice_id)
            return "The file could not be read. Try again."

    def _read(self, invoice_id: int) -> tuple[Document, Extracted] | str:
        with self.sessions.begin() as session:
            invoice = session.get(Invoice, invoice_id)
            if invoice is None or invoice.status not in ("received", "reading"):
                return "gone"
            invoice.status = "reading"
            whole = invoice.parent_id is None
        folder = self.folder(invoice_id)
        source = next(iter(folder.glob("original.*")), None)
        if source is None:
            return "The uploaded file is missing."
        try:
            doc = read_file(source, folder, self.settings)
        except Unreadable as error:
            return str(error)
        try:
            if structured.usable(doc):
                return doc, structured.extract(doc)
            found = self.extractor.extract(doc)
            starts = kinds.starts(found.answer.get("starts") if isinstance(found.answer, dict) else None, len(doc.pages))
            if whole and len(starts) > 1 and source.suffix == ".pdf":
                ranges = [(first, following - 1) for first, following in zip(starts, [*starts[1:], len(doc.pages) + 1], strict=True)]
                names = [f"page {a}" if a == b else f"pages {a} to {b}" for a, b in ranges]
                found.parts = list(zip(names, split_file(source, ranges, self.settings), strict=True))
            return doc, found
        except (ExtractorError, Unreadable) as error:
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
            if invoice is None or invoice.status not in ("received", "reading"):
                return "gone"  # decided already, by this process or by another one
            by = found.by or self.extractor.name
            invoice.document, invoice.extractor, invoice.usage = doc.to_json(), by, found.usage or None
            invoice.error, invoice.checked_at = None, now()
            if found.parts:
                return self._take_apart(session, invoice, found.parts)
            vendors = [v.data for v in session.scalars(select(Vendor).order_by(Vendor.id))]
            first = ground(found.answer, doc, masked=found.masked)
            vendor, _ = checks.match_vendor(first.fields["vendor_name"].value, first.fields["vendor_tax_id"].value, vendors)
            route = self._check(session, invoice, ground(found.answer, doc, checks.hints_for(vendor), found.masked))
            if route == "ready" and not self._accept(session, invoice):
                route = "duplicate"
            invoice.status = route
            failed = sorted({c["code"] for c in invoice.checks if not c["ok"]})
            audit.write(session, SYSTEM, "checked", invoice.ref, result=route, extractor=by, failed=failed, **found.usage)
            return route

    def _take_apart(self, session: Session, invoice: Invoice, parts: list[tuple[str, bytes]]) -> str:
        """Turn a file with several documents into one new entry for each. The file itself is kept."""
        first = session.scalar(select(Invoice).where(Invoice.sha256 == invoice.sha256, Invoice.id < invoice.id, Invoice.status.not_in(VOID)).order_by(Invoice.id))
        if first:
            invoice.status = "duplicate"
            invoice.checks = [checks.Check("duplicate", False, f"The same file was received before, as {first.ref}.", "duplicate").to_json()]
            audit.write(session, SYSTEM, "checked", invoice.ref, result="duplicate", failed=["duplicate"])
            return "duplicate"
        refs = []
        for pages, data in parts:
            child = Invoice(uploaded_by=invoice.uploaded_by, filename=invoice.filename, parent_id=invoice.id, part=pages,
                            sha256=hashlib.sha256(f"{invoice.sha256}:{pages}".encode()).hexdigest())
            session.add(child)
            session.flush()
            folder = self.folder(child.id)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "original.pdf").write_bytes(data)
            refs.append(child.ref)
        invoice.status = "split"
        audit.write(session, SYSTEM, "split", invoice.ref, into=refs)
        return "split"

    def work(self, stop: threading.Event, readers: int = 3) -> None:
        """Process whatever arrives until told to stop. Files are read side by side but decided in
        the order they came in, so the first copy of an invoice is always the original."""
        with ThreadPoolExecutor(readers, thread_name_prefix="read") as pool:
            while not stop.is_set():
                try:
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
                except Exception:  # the database may be out of reach for a moment. Whatever was being read is picked up again
                    log.exception("the worker stumbled and goes on")
                    stop.wait(2)

    def _fail(self, invoice_id: int, message: str) -> str:
        with self.sessions.begin() as session:
            invoice = session.get(Invoice, invoice_id)
            if invoice is None or invoice.status not in ("received", "reading"):
                return "gone"
            invoice.status, invoice.error = "failed", message[:400]
            audit.write(session, SYSTEM, "failed", invoice.ref, reason=message[:200])
        return "failed"

    @staticmethod
    def rules(session: Session) -> dict[str, Any]:
        stored = session.get(Rules, 1)
        return {**checks.RULES, **(stored.data if stored else {})}

    def _books(self, session: Session, invoice: Invoice, po_number: str | None) -> checks.Books:
        """What the company knows, as far as this invoice needs it."""
        # Later invoices count too once they are accepted: what they billed is gone from the order.
        others = (Invoice.id != invoice.id, Invoice.status.not_in(VOID), or_(Invoice.id < invoice.id, Invoice.status.in_(BOOKABLE)))
        past = [checks.Past(f"R-{x.id:04d}", x.vendor_id, x.number, x.issue_date, x.total, x.sha256) for x in session.execute(
            select(Invoice.id, Invoice.vendor_id, Invoice.number, Invoice.issue_date, Invoice.total, Invoice.sha256).where(*others).order_by(Invoice.id))]
        orders: dict[str, dict[str, Any]] = {}
        receipts: list[dict[str, Any]] = []
        if po_number:
            wanted = po_number.upper()
            for number, data in session.execute(select(Invoice.id, Invoice.extraction).where(*others, Invoice.po_number == wanted)):
                earlier, entry = Extraction.from_json(data), next(p for p in past if p.id == f"R-{number:04d}")
                entry.po_number, entry.lines = wanted, checks.billed_lines(earlier, entry.id)
                entry.subtotal = earlier.fields["subtotal"].number or entry.subtotal
            receipts = [r.data for r in session.scalars(select(GoodsReceipt).where(GoodsReceipt.po_number == wanted))]
        orders = {p.number: p.data for p in session.scalars(select(PurchaseOrder))}
        return checks.Books(orders, receipts, past, self.rules(session))

    def _check(self, session: Session, invoice: Invoice, extraction: Extraction) -> str:
        """Run all checks and copy the values that lists and searches need into columns."""
        doc = Document.from_json(invoice.document)
        fields = extraction.fields
        vendors = [v.data for v in session.scalars(select(Vendor).order_by(Vendor.id))]
        vendor, similar = checks.match_vendor(fields["vendor_name"].value, fields["vendor_tax_id"].value, vendors)
        books = self._books(session, invoice, fields["po_number"].value)
        results = checks.run(extraction, doc, vendor, similar, books, invoice.sha256, self.settings.today)
        bookable = extraction.doc_type in kinds.BOOKABLE
        invoice.coding = self._code(session, invoice, extraction, vendor) if bookable else []
        if vendor and bookable:
            results += checks.accounts([coding.Suggestion(**x) for x in invoice.coding])
        matched = checks.order_of(extraction, vendor, books) if bookable else None
        invoice.matching = matched[1] if matched else None
        invoice.extraction = extraction.to_json()
        invoice.checks = [c.to_json() for c in results]
        # A statement or a reminder names numbers and totals of invoices. It must not count as one of them.
        shown = {name: x.value for name, x in fields.items()} if bookable else {}
        invoice.vendor_id = vendor["id"] if vendor and bookable else None
        invoice.number = (shown.get("invoice_number") or "")[:80] or None
        invoice.po_number = (shown.get("po_number") or "")[:80].upper() or None
        invoice.issue_date, invoice.total, invoice.currency = fields["issue_date"].value, shown.get("total"), shown.get("currency")
        return checks.route(results)

    @staticmethod
    def _code(session: Session, invoice: Invoice, extraction: Extraction, vendor: dict | None) -> list[dict[str, Any]]:
        """An account for every line: what a person chose stays, the rest follows from earlier bookings."""
        known = [coding.Use(b.vendor_id, b.description, b.account, b.uses) for b in session.scalars(
            select(Booked).where(Booked.vendor_id == vendor["id"]).order_by(Booked.item, Booked.account))] if vendor else []
        old = invoice.coding or []
        out = []
        for i, line in enumerate(extraction.lines):
            chosen = old[i] if i < len(old) and old[i].get("by") else None
            out.append(chosen or coding.suggest(line["description"].value, known).to_json())
        return out

    @staticmethod
    def _learn(session: Session, invoice: Invoice) -> None:
        """Remember where the lines of an approved invoice went. Only called when a person decided."""
        for line, code in zip(Extraction.from_json(invoice.extraction).lines, invoice.coding or [], strict=False):
            description = line["description"].value
            if not description or not code["account"]:
                continue
            place = {"vendor_id": invoice.vendor_id, "item": key(description)[:120], "account": code["account"]}
            booked = session.get(Booked, tuple(place.values()))
            if booked is None:
                booked = Booked(**place, description=description[:300], uses=0)
                session.add(booked)
            booked.uses += 1
            session.flush()

    @staticmethod
    def _forget(session: Session, invoice: Invoice) -> None:
        """Undo _learn for an approval that was taken back."""
        for line, code in zip(Extraction.from_json(invoice.extraction).lines, invoice.coding or [], strict=False):
            description = line["description"].value
            if not description or not code["account"]:
                continue
            booked = session.get(Booked, (invoice.vendor_id, key(description)[:120], code["account"]))
            if booked is not None:
                booked.uses -= 1
                if booked.uses <= 0:
                    session.delete(booked)
                session.flush()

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
        if invoice.status not in (*OPEN, "duplicate", *also) or (invoice.extraction is None and invoice.status not in also):
            raise Refused(f"This invoice is {invoice.status.replace('_', ' ')} and can no longer be changed.")
        if version is not None and version != invoice.version:
            raise Refused("Somebody else changed this invoice in the meantime. Reload it and look again.")
        return invoice

    def correct(self, user: User, invoice_id: int, path: str, value: str | None, version: int | None = None) -> None:
        """Change one value by hand, then check everything again."""
        need(user, "edit")
        if path == "doc_type" or re.fullmatch(r"lines\.\d{1,3}\.account", path):
            return self._choose(user, invoice_id, path, value or "", version)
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
            if new == old and (new is None or target.status in ("confirmed", "corrected")):
                return
            if target.status == "unconfirmed" and old is not None:
                # Nobody read this value from the page. Whoever types one stands behind it, also when it is the same,
                # and no later value "puts the first one back". See _authors.
                old = f"{old} (not confirmed)"
            target.value, target.status, target.note = new, "corrected" if new is not None else "missing", f"Entered by {user.name}." if new is not None else ""
            session.add(Edit(invoice_id=invoice.id, user=user.email, path=path, old=old, new=new))
            route = self._check(session, invoice, extraction)
            # Correcting an invoice never approves it. It stays open until somebody decides.
            invoice.status = route if route != "ready" else "needs_review"
            invoice.version += 1
            audit.write(session, user.email, "corrected", invoice.ref, field=path, old=old, new=new)

    def _choose(self, user: User, invoice_id: int, path: str, value: str, version: int | None) -> None:
        """Set what is picked from a list: the type of the document, or the account of a line."""
        with _deciding, self.sessions.begin() as session:
            invoice = self._open(session, invoice_id, version)
            extraction = Extraction.from_json(invoice.extraction)
            if path == "doc_type":
                if value not in kinds.KINDS:
                    raise Refused("There is no such type of document.", 422)
                old, extraction.doc_type = extraction.doc_type, value
            else:
                index, chosen = int(path.split(".")[1]), list(invoice.coding or [])
                if index >= len(chosen):
                    raise Refused("There is no such line.", 422)
                if session.get(Account, value) is None:
                    raise Refused("There is no such account.", 422)
                old = chosen[index]["account"]
                chosen[index] = coding.Suggestion(value, True, f"Chosen by {user.name}.", user.email).to_json()
                invoice.coding = chosen
            session.add(Edit(invoice_id=invoice.id, user=user.email, path=path, old=old, new=value))
            route = self._check(session, invoice, extraction)
            invoice.status = route if route != "ready" else "needs_review"
            invoice.version += 1
            audit.write(session, user.email, "corrected", invoice.ref, field=path, old=old, new=value)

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
                if table == "lines":
                    invoice.coding = [x for i, x in enumerate(invoice.coding or []) if i != index]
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

    @staticmethod
    def _authors(session: Session, invoice_id: int) -> set[str]:
        """Who is behind a value that is not the one that was read. Putting the first value back undoes a change."""
        before: dict[str, str | None] = {}
        now_: dict[str, tuple[str, str | None]] = {}
        for edit in session.scalars(select(Edit).where(Edit.invoice_id == invoice_id).order_by(Edit.id)):
            if edit.path.endswith(".account"):  # choosing accounts is part of approving
                continue
            before.setdefault(edit.path, edit.old)
            now_[edit.path] = (edit.user, edit.new)
        return {user for path, (user, value) in now_.items() if value != before[path]}

    def obstacle(self, session: Session, user: User, invoice: Invoice) -> str | None:
        """Why this person cannot approve this invoice, or None."""
        need(user, "approve")
        failed = [c for c in invoice.checks or [] if not c["ok"]]
        if any(c["level"] == "duplicate" for c in failed):
            return "A duplicate cannot be approved. If the invoice number was misread, correct it first."
        if (invoice.extraction or {}).get("doc_type") not in kinds.BOOKABLE:
            return "Only an invoice or a credit note can be approved. If this is one, change its type first."
        if any(c["code"] == "required" for c in failed):
            return "A required value is still missing."
        if any(c["level"] == "high" for c in failed) and "approve_high_risk" not in PERMISSIONS[user.role]:
            return "Only a manager can accept a high-risk invoice."
        rules = self.rules(session)
        limits = rules["approval_limits"].get(user.role)
        if limits is not None:
            limit = limits.get(invoice.currency)
            if limit is None or invoice.total is None or abs(Decimal(invoice.total)) > Decimal(limit):
                allowed = f"A {user.role} can approve up to {Decimal(limit):,.0f} {invoice.currency}." if limit else f"No limit is set for a {user.role} in {invoice.currency}."
                return f"{allowed} This one needs a manager."
        if any(x["account"] is None for x in invoice.coding or []):
            return "Every line needs an account before the invoice can be approved."
        if rules["second_person"] and user.email in self._authors(session, invoice.id):
            return "You changed a value on this invoice, so somebody else has to approve it."
        return None

    @staticmethod
    def needs_reason(invoice: Invoice) -> list[dict[str, Any]]:
        """Failed checks that have to be explained in the note."""
        return [c for c in invoice.checks or [] if not c["ok"] and c["code"] not in SETTLED_BY_LOOKING]

    def approve(self, user: User, invoice_id: int, note: str = "", version: int | None = None) -> None:
        need(user, "approve")
        note = values.clean(note)[:500]
        with _deciding, self.sessions.begin() as session:
            invoice = self._open(session, invoice_id, version)
            self._check(session, invoice, Extraction.from_json(invoice.extraction))  # other invoices may have arrived since
            if reason := self.obstacle(session, user, invoice):
                raise Refused(reason, 403 if reason.startswith(("Only a manager", "A reviewer can", "No limit", "You changed")) else 409)
            failed = self.needs_reason(invoice)
            if failed and len(note) < NOTE_MINIMUM:
                raise Refused("Not every check passed. Say in the note why the invoice is all right.", 422)
            if not self._accept(session, invoice):
                raise Refused("An invoice with this vendor and number was already accepted, or the vendor is not on file.")
            self._learn(session, invoice)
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

    @staticmethod
    def held_by(session: Session, invoice: Invoice) -> str | None:
        """Why an accepted invoice has to stay as it is, or None while it has not left this system."""
        for export in session.scalars(select(Export).where(Export.invoice_id == invoice.id).order_by(Export.id)):
            if export.target != "ledger":
                return f"This invoice is in a {export.target.upper()} file that was handed out and has to be kept. Correct it where the file went."
            if export.state == "done":
                return "This invoice was sent to the ledger and has to be kept. Correct it there."
            if export.state == "sending":
                return "This invoice is on its way to the ledger. The ledger may hold it already, so it has to be kept. Send to the ledger again first."
        return None

    def _release(self, session: Session, invoice: Invoice) -> None:
        """Withdraw an invoice from the line for the ledger, or refuse because something holds it."""
        session.execute(delete(Export).where(Export.invoice_id == invoice.id, Export.target == "ledger", Export.state.in_(("queued", "refused"))))
        # Looked at after the write and not before: a try that started a moment ago has marked its row, and none can start now.
        if reason := self.held_by(session, invoice):
            raise Refused(reason)

    def take_back(self, user: User, invoice_id: int, note: str, version: int | None = None) -> None:
        """Open an accepted invoice again, as long as nothing has taken it over. It then waits for a person."""
        need(user, "take_back")
        note = values.clean(note)[:500]
        if len(note) < NOTE_MINIMUM:
            raise Refused("Say why the invoice is taken back.", 422)
        with _deciding, self.sessions.begin() as session:
            invoice = session.get(Invoice, invoice_id, with_for_update=True)
            if invoice is None:
                raise Refused("There is no such invoice.", 404)
            if invoice.status not in BOOKABLE:
                raise Refused("Only an accepted invoice can be taken back.")
            if version is not None and version != invoice.version:
                raise Refused("Somebody else changed this invoice in the meantime. Reload it and look again.")
            self._release(session, invoice)
            was = invoice.status
            if was == "approved":
                self._forget(session, invoice)
            session.execute(delete(Accepted).where(Accepted.invoice_id == invoice_id))
            invoice.status = "needs_review"  # so that it does not count as accepted while it is checked again
            session.flush()
            route = self._check(session, invoice, Extraction.from_json(invoice.extraction))
            invoice.status = "needs_review" if route == "ready" else route  # a person took it back, a person lets it go again
            invoice.decided_by = invoice.decided_at = invoice.decision_note = None
            invoice.version += 1
            audit.write(session, user.email, "taken back", invoice.ref, note=note, was=was)

    def erase(self, user: User, invoice_id: int) -> None:
        """Remove an invoice with everything read from it. The log keeps that it existed, not what it said."""
        need(user, "delete")
        with self.sessions.begin() as session:
            invoice = session.get(Invoice, invoice_id, with_for_update=True)
            if invoice is None:
                raise Refused("There is no such invoice.", 404)
            if invoice.status == "reading":
                raise Refused("The file is being read. Try again in a moment.")
            self._release(session, invoice)
            ref = invoice.ref
            for table in (Edit, Export, Accepted):
                session.execute(delete(table).where(table.invoice_id == invoice_id))
            session.delete(invoice)
            audit.write(session, user.email, "erased", ref)
        shutil.rmtree(self.folder(invoice_id), ignore_errors=True)


def in_short(check: dict[str, Any]) -> str:
    """The figures behind a failed check in one line, where it has figures. The title already says what is wrong."""
    if check.get("compare"):
        (first, here), (second, there) = check["compare"][:2]
        return f"{first}: {here}. {second}: {there}."
    equation = check.get("equation")
    if equation and Decimal(equation["difference"]):
        return f"{Decimal(equation['result']):,.2f} by the parts, {Decimal(equation['printed']):,.2f} is stated."
    return check["message"]


def summary(invoice: Invoice, exported: list[str], refused: bool = False) -> dict[str, Any]:
    failed = [c for c in invoice.checks or [] if not c["ok"]]
    read = lambda name: (invoice.extraction or {}).get("fields", {}).get(name, {}).get("value")
    worst = sorted(failed, key=lambda c: {"duplicate": 0, "high": 1}.get(c["level"], 2))
    return {"id": invoice.id, "ref": invoice.ref, "filename": invoice.filename, "created_at": invoice.created_at, "status": invoice.status,
            "vendor": read("vendor_name"), "number": invoice.number, "issue_date": invoice.issue_date, "due_date": read("due_date"), "total": invoice.total, "currency": invoice.currency,
            "doc_type": (invoice.extraction or {}).get("doc_type"), "part": invoice.part, "reason": worst[0]["message"] if worst else invoice.error, "open_checks": len(failed),
            "issue": {"code": worst[0]["code"], "title": title(worst[0]["code"]), "detail": in_short(worst[0])} if worst else None,
            "scanned": any(p["source"] == "ocr" for p in (invoice.document or {}).get("pages", [])), "exported": exported, "refused": refused}
