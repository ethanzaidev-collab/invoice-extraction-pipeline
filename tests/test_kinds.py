"""Files that are not one invoice: other documents, and several invoices in one PDF."""

from __future__ import annotations

import pytest
from conftest import DATA, load
from sqlalchemy import select

from invoicepipe import kinds
from invoicepipe.db import Audit, Invoice
from invoicepipe.extract import Extracted
from invoicepipe.service import Refused
from invoicepipe.words import Document, PageInfo, Word

NOTE = "Checked with the vendor by phone"


def get(service, number) -> Invoice:
    with service.sessions() as session:
        return session.get(Invoice, number)


def titled(*pages: tuple[str, ...]) -> Document:
    """Pages of body text whose first line is a title in larger type."""
    words = []
    for p, lines in enumerate(pages):
        for row, text in enumerate(lines):
            size = 0.03 if row == 0 else 0.012
            for i, word in enumerate(text.split()):
                words.append(Word(len(words) + 1, p, word, 0.05 + 0.08 * i, 0.05 + 0.05 * row, 0.12 + 0.08 * i, 0.05 + 0.05 * row + size, line=(len(words) and words[-1].line + (i == 0)) or 1))
    return Document([PageInfo(i, 595, 842, "text") for i in range(len(pages))], words)


@pytest.mark.parametrize(("title", "kind"), [
    ("Statement of account", "statement"), ("INVOICE", "invoice"), ("Tax invoice KC007807", "invoice"), ("Invoice No. 4471", "invoice"), ("Credit Memo", "credit_note"),
    ("Pro forma invoice", "quote"), ("Mahnung", "reminder"), ("Lieferschein", "delivery_note"), ("Invoice for the spring season", None), ("Our invoice policy", None),
])
def test_titles_are_recognised_whole_or_not_at_all(title, kind):
    found = kinds.headings(titled((title, "some text below", "more text below", "and more of it")))
    assert [h.kind for h in found] == ([kind] if kind else [])


def test_a_label_in_small_type_is_not_a_title():
    assert kinds.headings(titled(("Wrenmoot", "Purchase order", "Statement", "Quote", "text"))) == []


@pytest.mark.parametrize(("answer", "clean"), [
    ([1], [1]), ([1, 3], [1, 3]), ([3, 1, 3], [1, 3]), ([2], [1]), ([], [1]), (None, [1]), ("1,2", [1]), ([1, 9], [1]), ([0, 1], [1]), ([1, True], [1]), ([1, 2.0], [1]), ([[1]], [1]),
])
def test_odd_page_numbers_mean_one_document(answer, clean):
    assert kinds.starts(answer, 4) == clean


# Not an invoice


def test_a_statement_is_never_booked_and_a_person_can_say_it_is_an_invoice(service, people, other_samples):
    data = (DATA / "samples" / other_samples["S-16"]["file"]).read_bytes()
    number = service.upload(people["clerk"], "statement.pdf", data)
    assert service.process(number) == "needs_review"
    invoice = get(service, number)
    assert invoice.extraction["doc_type"] == "statement" and [c["code"] for c in invoice.checks if not c["ok"]] == ["document_type"]
    with pytest.raises(Refused, match="Only an invoice"):
        service.approve(people["manager"], number, NOTE)
    service.correct(people["reviewer"], number, "doc_type", "invoice")
    checks = {c["code"] for c in get(service, number).checks if not c["ok"]}
    assert "required" in checks and "document_type" in checks  # the page is still headed "Statement"
    for wrong in ("", "approved", "INVOICE"):
        with pytest.raises(Refused, match="no such type"):
            service.correct(people["reviewer"], number, "doc_type", wrong)
    service.correct(people["reviewer"], number, "doc_type", "statement")
    service.reject(people["reviewer"], number, "Not an invoice")
    assert get(service, number).status == "rejected"


def test_an_extractor_cannot_make_an_invoice_out_of_a_statement(service, people, other_samples, readings):
    """The right answer for an invoice, on a page that is headed otherwise."""
    doc, answer = readings["S-05"]
    number = service.upload(people["clerk"], "x.pdf", b"%PDF-x")
    doc = Document.from_json(doc)
    tall = next(w for w in doc.words if w.text == "INVOICE")
    tall.text = "Statement"
    service.decide(number, (doc, Extracted(answer)))
    assert "document_type" in {c["code"] for c in get(service, number).checks if not c["ok"]}


def test_calling_an_invoice_something_else_books_nothing(service, people, readings):
    doc, answer = readings["S-01"]
    for kind in ("statement", "quote", "other", "approved", 7):
        number = service.upload(people["clerk"], "x.pdf", b"%PDF-" + str(kind).encode())
        assert service.decide(number, (Document.from_json(doc), Extracted({**answer, "doc_type": kind}))) != "ready", kind
        assert get(service, number).status == ("needs_review" if kind != 7 else "duplicate"), kind  # an unknown kind is read as an invoice, with a remark


# Several invoices in one file


@pytest.fixture
def taken_apart(service, people, other_samples):
    data = (DATA / "samples" / other_samples["S-17"]["file"]).read_bytes()
    number = service.upload(people["clerk"], "scans.pdf", data)
    assert service.process(number) == "split"
    children = service.waiting()
    return number, children, [service.process(c) for c in children], data


def test_each_invoice_of_a_file_goes_its_own_way(service, people, other_samples, taken_apart):
    number, children, routes, data = taken_apart
    want = other_samples["S-17"]["parts"]
    assert routes == ["ready"] * 3
    found = [get(service, c) for c in children]
    assert [(x.extraction["fields"]["vendor_name"]["value"], x.number, x.total) for x in found] == [(p["vendor_name"], p["invoice_number"], p["total"]) for p in want]
    assert [(x.parent_id, x.part, x.filename) for x in found] == [(number, f"page {i}", "scans.pdf") for i in (1, 2, 3)]
    assert [len(x.document["pages"]) for x in found] == [1, 1, 1]
    again = service.upload(people["clerk"], "again.pdf", data)
    assert service.process(again) == "duplicate" and service.waiting() == []
    with pytest.raises(Refused):
        service.approve(people["manager"], again, NOTE)
    with pytest.raises(Refused):
        service.approve(people["manager"], number, NOTE)
    with service.sessions() as session:
        assert next(e for e in session.scalars(select(Audit)) if e.action == "split").detail == {"into": [f"R-{c:04d}" for c in children]}


def test_erasing_the_file_keeps_the_invoices_that_came_out_of_it(service, people, taken_apart):
    number, children, _, _ = taken_apart
    service.erase(people["manager"], number)
    assert not service.folder(number).exists()
    assert all(get(service, c).parent_id is None and (service.folder(c) / "original.pdf").is_file() for c in children)


def test_a_part_is_not_taken_apart_again(service, people, taken_apart):
    _, children, _, data = taken_apart
    with service.sessions.begin() as session:
        child = session.get(Invoice, children[0])
        child.status = "received"
        session.connection().exec_driver_sql("DELETE FROM accepted")
    (service.folder(children[0]) / "original.pdf").write_bytes(data)
    assert service.process(children[0]) != "ready" and service.waiting() == []
    assert "several_documents" in {c["code"] for c in get(service, children[0]).checks if not c["ok"]}


def test_a_missed_second_invoice_is_noticed(service, people, other_samples):
    """The extractor answers for the first invoice and does not mention the others."""
    data = (DATA / "samples" / other_samples["S-17"]["file"]).read_bytes()
    number = service.upload(people["clerk"], "scans.pdf", data)
    doc, found = service.read(number)
    found.parts = None
    found.answer["starts"] = [1]
    assert service.decide(number, (doc, found)) != "ready"


def test_long_invoices_are_not_cut(dev):
    import sys

    sys.path.insert(0, str(DATA.parent / "eval"))
    from common import load_readings

    from invoicepipe.extract.offline import OfflineExtractor

    readings, extractor = load_readings("dev"), OfflineExtractor("Quillfennel Interiors Inc.")
    long = [t for t in dev if t["pages"] > 1]
    assert len(long) > 8
    for record in long:
        doc = Document.from_json(readings[record["id"]])
        assert extractor.extract(doc).answer["starts"] == [1], record["id"]
        assert {h.page for h in kinds.headings(doc)} <= {0}, record["id"]


def test_the_corpus_has_every_kind():
    for split in ("dev", "test"):
        records = load(f"truth/{split}_other.json")
        assert {r["doc_type"] for r in records} == {"invoice", *kinds.OTHERS} and any(r["starts"] != list(range(1, len(r["starts"]) + 1)) for r in records)
