"""Who may do what, in which state, and only once."""

from __future__ import annotations

import threading

import pytest
from sqlalchemy import select, text

from invoicepipe import audit
from invoicepipe.db import Accepted, Audit, Edit, Export, Invoice
from invoicepipe.export import DemoLedger, LedgerError, export_file, send_to_ledger, to_csv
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
