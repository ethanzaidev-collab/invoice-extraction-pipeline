"""Who may do what, in which state, and only once."""

from __future__ import annotations

import threading

import pytest
from sqlalchemy import select, text

from invoicepipe import audit
from invoicepipe.db import Accepted, Audit, Booked, Edit, Export, Invoice
from invoicepipe.export import DemoLedger, LedgerError, earlier_files, export_file, file_again, send_to_ledger, to_csv
from invoicepipe.service import Refused, safe_name

NOTE = "Checked with the vendor by phone"


def get(service, number) -> Invoice:
    with service.sessions() as session:
        return session.get(Invoice, number)


class FakeLedger:
    """Behaves like the demo ledger; can lose its answer after storing the bill."""

    def __init__(self):
        self.bills: dict[str, dict] = {}
        self.lose_answers = 0
        self.calls = 0

    def send(self, bill, key):
        self.calls += 1
        self.bills.setdefault(key, bill)
        if self.lose_answers:
            self.lose_answers -= 1
            raise LedgerError("The ledger did not answer.")
        return f"BILL-{list(self.bills).index(key) + 1}"


def test_routes_of_the_samples(receive):
    assert receive("S-01")[1] == "ready"
    assert receive("S-02")[1] == "ready"
    assert receive("S-05")[1] == "needs_review"
    assert receive("S-07")[1] == "high_risk"
    assert receive("S-08")[1] == "high_risk"
    assert receive("S-01", b"\n")[1] == "duplicate"
    assert receive("S-01")[1] == "duplicate"


def test_correcting_rechecks_but_never_approves(service, people, receive):
    number, _ = receive("S-05")
    service.correct(people["reviewer"], number, "total", "389.92", 1)
    after = get(service, number)
    assert after.status == "needs_review" and all(c["ok"] for c in after.checks)
    with service.sessions() as session:
        edit = session.scalars(select(Edit)).one()
    assert (edit.user, edit.path, edit.old, edit.new) == (people["reviewer"].email, "total", "383.92", "389.92")
    with pytest.raises(Refused, match="somebody else"):
        service.approve(people["reviewer"], number, "", 2)
    service.approve(people["manager"], number, "", 2)
    assert get(service, number).status == "approved"


def test_a_correction_must_be_a_value_of_its_kind(service, people, receive):
    number, _ = receive("S-05")
    for path, value in (("total", "a lot"), ("issue_date", "yesterday"), ("total", ""), ("nonsense", "1"), ("lines.99.amount", "1.00"), ("lines.0.status", "x"), ("__class__", "x")):
        with pytest.raises(Refused):
            service.correct(people["reviewer"], number, path, value)
    assert get(service, number).version == 1


def test_two_people_cannot_overwrite_each_other(service, people, receive):
    number, _ = receive("S-05")
    service.correct(people["reviewer"], number, "total", "389.92", 1)
    for action in (lambda: service.correct(people["manager"], number, "total", "1.00", 1), lambda: service.approve(people["manager"], number, NOTE, 1), lambda: service.reject(people["manager"], number, NOTE, 1)):
        with pytest.raises(Refused, match="Somebody else"):
            action()


def test_failed_checks_need_a_reason(service, people, receive):
    number, _ = receive("S-05")
    for note in ("", "ok", "         "):
        with pytest.raises(Refused, match="Say in the note"):
            service.approve(people["reviewer"], number, note)
    service.approve(people["reviewer"], number, NOTE)
    assert get(service, number).decision_note == NOTE


def test_high_risk_needs_a_manager(service, people, receive):
    number, _ = receive("S-07")
    with pytest.raises(Refused, match="Only a manager"):
        service.approve(people["reviewer"], number, NOTE)
    service.approve(people["manager"], number, NOTE)
    assert get(service, number).status == "approved"


def test_a_duplicate_cannot_be_approved_by_anyone(service, people, receive):
    receive("S-01")
    number, status = receive("S-01", b"\n")
    assert status == "duplicate"
    with pytest.raises(Refused, match="duplicate"):
        service.approve(people["manager"], number, NOTE)


def test_decided_invoices_are_closed(service, people, receive):
    ready, _ = receive("S-01")
    rejected, _ = receive("S-05")
    service.reject(people["reviewer"], rejected, "Not ours")
    for number in (ready, rejected):
        for action in (lambda n=number: service.correct(people["manager"], n, "total", "1.00"), lambda n=number: service.approve(people["manager"], n, NOTE), lambda n=number: service.reject(people["manager"], n, NOTE)):
            with pytest.raises(Refused, match="no longer"):
                action()


def test_the_same_invoice_is_accepted_once_when_two_people_approve_at_the_same_moment(service, people, receive):
    first, _ = receive("S-05")
    with service.sessions.begin() as session:  # a second copy that slipped past the duplicate check
        original = session.get(Invoice, first)
        copy = Invoice(uploaded_by="x", filename="copy.pdf", sha256="other", status="needs_review", document=original.document, extraction=original.extraction,
                       checks=original.checks, vendor_id=original.vendor_id, number=original.number)
        session.add(copy)
        session.flush()
        second = copy.id
    results, barrier = [], threading.Barrier(2)

    def approve(number):
        barrier.wait()
        try:
            service.approve(people["manager"], number, NOTE)
            results.append("approved")
        except Refused:
            results.append("refused")

    threads = [threading.Thread(target=approve, args=(n,)) for n in (first, second)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["approved", "refused"]
    with service.sessions() as session:
        assert len(list(session.scalars(select(Accepted)))) == 1


def test_the_database_itself_refuses_a_second_acceptance(service, receive):
    number, _ = receive("S-01")
    with service.sessions.begin() as session:
        other = Invoice(uploaded_by="x", filename="x", sha256="x", vendor_id="V01", number=get(service, number).number)
        session.add(other)
        session.flush()
        assert service._accept(session, other) is False


# Exports


def test_every_invoice_is_exported_once_per_target(service, people, receive):
    receive("S-01")
    receive("S-02")
    receive("S-05")  # waits for a person, so it must not leave
    ledger = FakeLedger()
    assert send_to_ledger(service, people["manager"], ledger)["sent"] == ["R-0001", "R-0002"]
    assert send_to_ledger(service, people["manager"], ledger)["sent"] == []
    assert ledger.calls == 2
    assert export_file(service, people["manager"], "csv")[1] == 2
    assert export_file(service, people["manager"], "csv")[1] == 0
    assert export_file(service, people["manager"], "json")[1] == 2


def test_a_lost_answer_does_not_book_a_bill_twice(service, people, receive):
    receive("S-01")
    receive("S-02")
    ledger = FakeLedger()
    ledger.lose_answers = 1
    first = send_to_ledger(service, people["manager"], ledger)
    assert first["sent"] == [] and first["waiting"] == 2 and "did not answer" in first["problem"]
    assert send_to_ledger(service, people["manager"], ledger)["sent"] == ["R-0001", "R-0002"]
    assert len(ledger.bills) == 2


def test_the_demo_ledger_honours_its_key():
    from fastapi.testclient import TestClient

    from invoicepipe.ledger_app import create_app

    ledger = DemoLedger("", TestClient(create_app(), base_url="http://127.0.0.1:8231"))
    assert ledger.send({"total": "1.00"}, "k1") == ledger.send({"total": "1.00"}, "k1")
    assert ledger.send({"total": "1.00"}, "k2") != ledger.send({"total": "1.00"}, "k1")
    assert len(ledger.client.get("/api/bills").json()) == 2
    assert ledger.client.get("/api/bills", headers={"Host": "evil.example"}).status_code == 400


def test_spreadsheet_formulas_are_defused():
    text_ = to_csv([{"vendor_name": '=HYPERLINK("http://x.example","y")', "invoice_number": "@SUM(1)", "accepted_by": "+1", "bank_account": "-cmd", "total": "-59.30"}])
    row = text_.splitlines()[1]
    assert "'=HYPERLINK" in row and "'@SUM(1)" in row and "'-cmd" in row
    assert ",-59.30," in row  # a negative amount stays a number


# Log and deletion


def test_the_log_shows_tampering(service, people, receive):
    receive("S-01")
    receive("S-05")
    with service.sessions.begin() as session:
        assert audit.verify(session) is None
    with service.sessions.begin() as session:
        session.execute(text("UPDATE audit SET action = 'nothing' WHERE id = 2"))
        session.expire_all()
        assert "Entry 2 was changed" in audit.verify(session)
        session.rollback()
    with service.sessions.begin() as session:
        session.execute(text("DELETE FROM audit WHERE id = 2"))
        assert "does not follow" in audit.verify(session)


def test_erasing_leaves_nothing_behind(service, people, receive):
    number, _ = receive("S-05")
    receive("S-01")
    service.correct(people["reviewer"], number, "total", "389.92")
    content = [v["value"] for v in get(service, number).extraction["fields"].values() if v["value"] and len(v["value"]) > 4]
    folder = service.folder(number)
    assert folder.exists()
    service.erase(people["manager"], number)
    assert not folder.exists() and get(service, number) is None
    with service.sessions() as session:
        for table in (Edit, Export, Accepted):
            assert not list(session.scalars(select(table).where(table.invoice_id == number)))
        entries = [e for e in session.scalars(select(Audit)) if e.action == "erased"]
        assert len(entries) == 1 and entries[0].detail == {}
    assert content


def test_a_booked_invoice_is_kept(service, people, receive):
    number, _ = receive("S-01")
    send_to_ledger(service, people["manager"], FakeLedger())
    with pytest.raises(Refused, match="has to be kept"):
        service.erase(people["manager"], number)


def test_an_extractor_that_fails_sends_the_file_to_a_person(service, people, samples, monkeypatch):
    from conftest import DATA

    number = service.upload(people["clerk"], "a.pdf", (DATA / "samples" / samples["S-01"]["file"]).read_bytes())
    monkeypatch.setattr(service.extractor, "extract", lambda doc: 1 / 0)
    assert service.process(number) == "failed"
    assert get(service, number).error == "The extractor stopped with an error."


@pytest.mark.parametrize("answer", [None, [], "approved", {"status": "ready"}, {"fields": {"total": {"value": "1.00", "words": [1]}}}, {"fields": "x", "lines": 3}])
def test_a_useless_answer_never_passes(service, people, receive, samples, readings, answer):
    from conftest import DATA

    from invoicepipe.extract import Extracted
    from invoicepipe.words import Document

    number = service.upload(people["clerk"], "a.pdf", (DATA / "samples" / samples["S-01"]["file"]).read_bytes())
    assert service.decide(number, (Document.from_json(readings["S-01"][0]), Extracted(answer))) != "ready"


def test_a_failed_file_can_be_tried_again_or_rejected(service, people, samples, monkeypatch):
    from conftest import DATA

    from invoicepipe.extract import ExtractorError

    data = (DATA / "samples" / samples["S-01"]["file"]).read_bytes()
    number = service.upload(people["clerk"], "a.pdf", data)

    def busy(doc):
        raise ExtractorError("The provider is limiting requests at the moment. Try again later.")

    with monkeypatch.context() as patch:
        patch.setattr(service.extractor, "extract", busy)
        assert service.process(number) == "failed"
    assert "limiting requests" in get(service, number).error
    with pytest.raises(Refused):
        service.retry(people["auditor"], number)
    service.retry(people["clerk"], number)
    assert service.process(number) == "ready" and get(service, number).error is None
    with pytest.raises(Refused, match="could not be read"):
        service.retry(people["clerk"], number)
    broken = service.upload(people["clerk"], "b.pdf", b"%PDF-1.4 nothing")
    assert service.process(broken) == "failed"
    service.reject(people["reviewer"], broken, "Not a real file")
    assert get(service, broken).status == "rejected"


def test_a_missing_line_can_be_added_and_an_extra_one_removed(service, people, samples, readings):
    from conftest import DATA

    from invoicepipe.extract import Extracted
    from invoicepipe.words import Document

    doc, answer = readings["S-01"]
    short = {**answer, "lines": answer["lines"][1:]}
    number = service.upload(people["clerk"], "a.pdf", (DATA / "samples" / samples["S-01"]["file"]).read_bytes())
    assert service.decide(number, (Document.from_json(doc), Extracted(short))) == "needs_review"
    ravi = people["reviewer"]
    service.change_rows(ravi, number, "lines", None)
    last = len(short["lines"])
    for name, value in samples["S-01"]["lines"][0].items():
        if value["value"] is not None:
            service.correct(ravi, number, f"lines.{last}.{name}", value["value"])
    assert all(c["ok"] for c in get(service, number).checks)
    service.change_rows(ravi, number, "lines", 0)
    assert not all(c["ok"] for c in get(service, number).checks)
    for table, index in (("lines", 99), ("fields", None), ("lines", -1)):
        with pytest.raises(Refused):
            service.change_rows(ravi, number, table, index)
    with pytest.raises(Refused):
        service.change_rows(people["clerk"], number, "lines", None)


@pytest.mark.parametrize(("name", "shown"), [("../../etc/passwd", "passwd"), ("C:\\x\\bill.pdf", "bill.pdf"), ("a\u202efdp.exe", "afdp.exe"), ("", "unnamed file"), ("x" * 500, "x" * 120), ("a\r\nb.pdf", "ab.pdf")])
def test_file_names_are_cleaned_for_display(name, shown):
    assert safe_name(name) == shown


def test_the_worker_outlives_a_file_it_cannot_open(service, people, samples, monkeypatch):
    """A full disk while one file is opened used to end the thread, and every later upload stayed at "reading"."""
    import time

    from conftest import DATA

    import invoicepipe.service as module

    monkeypatch.setattr(module, "read_file", lambda *a, **k: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    data = (DATA / "samples" / samples["S-01"]["file"]).read_bytes()
    numbers = [service.upload(people["clerk"], "a.pdf", data + salt) for salt in (b"", b"\n")]
    stop = threading.Event()
    worker = threading.Thread(target=service.work, args=(stop,), daemon=True)
    worker.start()
    try:
        for _ in range(100):
            if all(get(service, n).status == "failed" for n in numbers):
                break
            time.sleep(0.1)
        assert worker.is_alive() and [get(service, n).status for n in numbers] == ["failed", "failed"]
        assert "could not be read" in get(service, numbers[0]).error
    finally:
        stop.set()
        worker.join(5)


def test_the_worker_outlives_a_database_that_is_out_of_reach(service, monkeypatch):
    import time

    calls = []
    monkeypatch.setattr(service, "waiting", lambda: calls.append(1) or (_ for _ in ()).throw(RuntimeError("database is locked")))
    stop = threading.Event()
    worker = threading.Thread(target=service.work, args=(stop,), daemon=True)
    worker.start()
    time.sleep(0.3)
    alive = worker.is_alive()
    stop.set()
    worker.join(5)
    assert alive and calls and not worker.is_alive()


def test_an_invoice_is_decided_once(service, people, receive, readings):
    """A second decision used to find the first one's acceptance and call the invoice a copy of itself."""
    import copy

    from invoicepipe.extract import Extracted
    from invoicepipe.words import Document

    number, route = receive("S-01")
    doc, answer = readings["S-01"]
    assert route == "ready"
    assert service.decide(number, (Document.from_json(copy.deepcopy(doc)), Extracted(copy.deepcopy(answer)))) == "gone"
    assert service.decide(number, "The file could not be read.") == "gone"
    assert get(service, number).status == "ready"


def test_entries_written_at_the_same_moment_stay_one_chain(service):
    """A sign-in writes nothing before its entry. On SQLite two of them used to read the same last hash."""
    failures = []

    def sign_in():
        try:
            for _ in range(25):
                with service.sessions.begin() as session:
                    audit.write(session, "somebody", "signed in")
        except Exception as error:
            failures.append(error)

    threads = [threading.Thread(target=sign_in) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with service.sessions() as session:
        assert not failures and audit.verify(session) is None
        assert len([e for e in session.scalars(select(Audit)) if e.action == "signed in"]) == 150


def test_standing_behind_a_value_nobody_read_counts_as_changing_it(service, people, samples, readings):
    """Typing the same value over one the page does not show made it "entered by a person" without an author."""
    import copy

    from conftest import DATA

    from invoicepipe.extract import Extracted
    from invoicepipe.words import Document

    doc, answer = readings["S-01"]
    claim = copy.deepcopy(answer)
    claim["fields"]["total"]["words"] = []  # a total with no place on the page
    number = service.upload(people["clerk"], "a.pdf", (DATA / "samples" / samples["S-01"]["file"]).read_bytes())
    assert service.decide(number, (Document.from_json(copy.deepcopy(doc)), Extracted(claim))) == "needs_review"
    total = get(service, number).total
    service.correct(people["reviewer"], number, "total", total, 1)
    after = get(service, number)
    assert after.extraction["fields"]["total"]["status"] == "corrected" and all(c["ok"] for c in after.checks)
    with pytest.raises(Refused, match="somebody else"):
        service.approve(people["reviewer"], number, "", 2)
    service.correct(people["manager"], number, "total", total, 2)  # nothing changes, and nobody takes it over
    assert get(service, number).version == 2
    service.approve(people["manager"], number, "", 2)
    assert get(service, number).status == "approved"


class Picky(FakeLedger):
    """Cannot take one of the bills, the way QuickBooks cannot take a number of more than 21 characters."""

    def __init__(self, refuses: str, only_this: bool = True, refused: bool = False):
        super().__init__()
        self.refuses, self.only_this, self.refused = refuses, only_this, refused

    def send(self, bill, key):
        if bill["reference"] == self.refuses:
            self.calls += 1
            raise LedgerError(f"The ledger cannot take {bill['invoice_number']}.", only_this=self.only_this, refused=self.refused)
        return super().send(bill, key)


def test_one_bill_the_ledger_cannot_take_does_not_hold_up_the_rest(service, people, receive):
    first, _ = receive("S-01")
    receive("S-02")
    receive("S-04")
    ledger = Picky("R-0001")
    result = send_to_ledger(service, people["manager"], ledger)
    assert result["sent"] == ["R-0002", "R-0003"] and result["waiting"] == 1 and "cannot take" in result["problem"]
    again = send_to_ledger(service, people["manager"], ledger)
    assert again["sent"] == [] and again["waiting"] == 1 and len(ledger.bills) == 2
    with pytest.raises(Refused, match="on its way to the ledger"):
        service.erase(people["manager"], first)
    ledger.refuses = ""  # the setup file was put right
    assert send_to_ledger(service, people["manager"], ledger) == {"sent": ["R-0001"], "waiting": 0, "problem": None}


def test_a_ledger_that_is_down_is_not_asked_again_for_every_bill(service, people, receive):
    receive("S-01")
    receive("S-02")
    ledger = Picky("R-0001", only_this=False)
    result = send_to_ledger(service, people["manager"], ledger)
    assert result["sent"] == [] and result["waiting"] == 2 and ledger.calls == 1


def test_a_tax_amount_accepted_without_a_rate_is_exported(service, people, samples, readings):
    """The record used to say 0.00 for the tax while the total contained it."""
    import copy
    from decimal import Decimal

    from conftest import DATA

    from invoicepipe.export import record
    from invoicepipe.extract import Extracted
    from invoicepipe.words import Document

    doc, answer = readings["S-01"]
    no_rate = copy.deepcopy(answer)
    no_rate["taxes"] = []
    number = service.upload(people["clerk"], "a.pdf", (DATA / "samples" / samples["S-01"]["file"]).read_bytes())
    assert service.decide(number, (Document.from_json(copy.deepcopy(doc)), Extracted(no_rate))) == "needs_review"
    assert [c["code"] for c in get(service, number).checks if not c["ok"]] == ["tax_math"]
    service.approve(people["manager"], number, NOTE, 1)
    bill = record(get(service, number))
    assert Decimal(bill["tax_total"]) > 0 and bill["taxes"] == []
    assert Decimal(bill["subtotal"]) + Decimal(bill["shipping"] or 0) - Decimal(bill["discount"] or 0) + Decimal(bill["tax_total"]) == Decimal(bill["total"])


def test_an_accepted_invoice_can_be_taken_back_until_it_has_left(service, people, receive):
    number, route = receive("S-01")
    assert route == "ready"
    with pytest.raises(Refused, match="role"):
        service.take_back(people["reviewer"], number, NOTE)
    with pytest.raises(Refused, match="Say why"):
        service.take_back(people["manager"], number, "oops")
    with pytest.raises(Refused, match="Somebody else"):
        service.take_back(people["manager"], number, NOTE, version=99)
    service.take_back(people["manager"], number, NOTE)
    back = get(service, number)
    assert (back.status, back.decided_by, back.version) == ("needs_review", None, 2)
    with service.sessions() as session:
        assert session.scalars(select(Accepted)).all() == []
        entry = next(e for e in session.scalars(select(Audit)) if e.action == "taken back")
        assert (entry.user, entry.invoice_ref, entry.detail) == (people["manager"].email, "R-0001", {"note": NOTE, "was": "ready"})
    assert send_to_ledger(service, people["manager"], FakeLedger())["sent"] == []  # it is not accepted any more
    with pytest.raises(Refused, match="Only an accepted"):
        service.take_back(people["manager"], number, NOTE)

    service.approve(people["manager"], number, "", 2)  # nothing was changed, so the same person may
    assert send_to_ledger(service, people["manager"], FakeLedger())["sent"] == ["R-0001"]
    with pytest.raises(Refused, match="sent to the ledger"):
        service.take_back(people["manager"], number, NOTE)
    assert get(service, number).status == "approved"


def test_an_invoice_in_a_file_stays_as_it_is(service, people, receive):
    number, _ = receive("S-01")
    assert export_file(service, people["manager"], "csv")[1] == 1
    for action in (lambda: service.take_back(people["manager"], number, NOTE), lambda: service.erase(people["manager"], number)):
        with pytest.raises(Refused, match="CSV file that was handed out"):
            action()
    assert get(service, number).status == "ready"


def test_taking_back_an_approval_forgets_what_it_taught(service, people, receive):
    def learned() -> dict:
        with service.sessions() as session:
            return {(b.vendor_id, b.item, b.account): b.uses for b in session.scalars(select(Booked))}

    number, _ = receive("S-05")
    before = learned()
    service.approve(people["reviewer"], number, NOTE)
    assert sum(learned().values()) > sum(before.values())
    service.take_back(people["manager"], number, NOTE)
    assert learned() == before
    after = get(service, number)
    assert after.status == "needs_review" and [c["code"] for c in after.checks if not c["ok"]] == ["total"]
    service.reject(people["reviewer"], number, "Wrong total")


def test_a_bill_the_ledger_refused_can_be_taken_back(service, people, receive):
    stuck, _ = receive("S-01")
    receive("S-02")
    ledger = Picky("R-0001", refused=True)
    for _ in range(2):
        result = send_to_ledger(service, people["manager"], ledger)
        assert result["waiting"] == 1 and "cannot take" in result["problem"]
    with service.sessions() as session:
        assert session.scalar(select(Export.state).where(Export.invoice_id == stuck)) == "refused"
        entries = [e for e in session.scalars(select(Audit)) if e.action == "not taken by the ledger"]
        assert len(entries) == 1 and entries[0].invoice_ref == "R-0001" and "cannot take" in entries[0].detail["reason"]
    service.take_back(people["manager"], stuck, NOTE)
    assert send_to_ledger(service, people["manager"], ledger) == {"sent": [], "waiting": 0, "problem": None}
    service.reject(people["manager"], stuck, "The number is too long for the ledger")
    with service.sessions() as session:
        assert session.scalars(select(Export).where(Export.invoice_id == stuck)).all() == []


def test_a_refusal_after_a_lost_answer_proves_nothing(service, people, receive):
    """The first try may have reached the ledger. What it says later about another request does not take that back."""
    number, _ = receive("S-01")
    lossy = FakeLedger()
    lossy.lose_answers = 1
    assert send_to_ledger(service, people["manager"], lossy)["sent"] == []
    send_to_ledger(service, people["manager"], Picky("R-0001", refused=True))
    with service.sessions() as session:
        assert session.scalar(select(Export.state).where(Export.invoice_id == number)) == "sending"
    with pytest.raises(Refused, match="may hold it already"):
        service.take_back(people["manager"], number, NOTE)
    assert send_to_ledger(service, people["manager"], lossy)["sent"] == ["R-0001"]


def test_a_bill_that_was_never_tried_can_be_taken_back(service, people, receive):
    receive("S-01")
    behind, _ = receive("S-02")
    send_to_ledger(service, people["manager"], Picky("R-0001", only_this=False))  # the ledger is down at the first bill
    with service.sessions() as session:
        assert session.scalar(select(Export.state).where(Export.invoice_id == behind)) == "queued"
    service.take_back(people["manager"], behind, NOTE)
    assert get(service, behind).status == "needs_review"


def test_a_lost_file_can_be_made_again(service, people, receive):
    receive("S-01")
    receive("S-02")
    first, count = export_file(service, people["manager"], "csv")
    receive("S-04")
    export_file(service, people["manager"], "json")
    files = earlier_files(service, people["manager"])
    assert [(f["target"], f["invoices"], f["by"]) for f in files] == [("json", 3, people["manager"].name), ("csv", 2, people["manager"].name)]
    assert file_again(service, people["manager"], files[1]["id"]) == (first, count, "csv")
    assert export_file(service, people["manager"], "csv")[1] == 1  # making it again did not put anything back in line
    with service.sessions() as session:
        again = [e for e in session.scalars(select(Audit)) if e.action == "exported again"]
        assert len(again) == 1 and again[0].detail == {"target": "csv", "file": files[1]["id"], "invoices": ["R-0001", "R-0002"]}
        other = next(e.id for e in session.scalars(select(Audit)) if e.action == "checked")
    for missing in (other, 10_000):
        with pytest.raises(Refused, match="no such file"):
            file_again(service, people["manager"], missing)
    for action in (lambda: earlier_files(service, people["reviewer"]), lambda: file_again(service, people["reviewer"], files[0]["id"])):
        with pytest.raises(Refused, match="role"):
            action()


def test_taking_back_and_a_try_for_the_ledger_cannot_both_win(service, people, receive, monkeypatch):
    """Both go by the same row. Taking back writes first and looks afterwards, so a try that marked the row a moment ago is seen."""
    number, _ = receive("S-01")
    send_to_ledger(service, people["manager"], Picky("R-0001", refused=True))
    looked, look = [], service.held_by

    def held_by(session, invoice):
        looked.append(session.scalars(select(Export.state).where(Export.invoice_id == invoice.id)).all())
        return look(session, invoice)

    monkeypatch.setattr(service, "held_by", held_by)
    service.take_back(people["manager"], number, NOTE)
    assert looked == [[]], "the row was withdrawn before anybody asked whether the invoice is held"

    again, _ = receive("S-02")
    send_to_ledger(service, people["manager"], Picky("R-0002", refused=True))
    with service.sessions.begin() as session:
        session.scalars(select(Export).where(Export.invoice_id == again)).one().state = "sending"  # a try is under way
    for action in (lambda: service.take_back(people["manager"], again, NOTE), lambda: service.erase(people["manager"], again)):
        with pytest.raises(Refused, match="may hold it already"):
            action()
    with service.sessions() as session:
        assert session.scalar(select(Export.state).where(Export.invoice_id == again)) == "sending"  # the refusal put nothing away
    assert get(service, again).status == "ready"
