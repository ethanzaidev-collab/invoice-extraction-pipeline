"""E-invoices: read without a model, checked like any other, and compared with the page they travel with."""

from __future__ import annotations

import io
from decimal import Decimal

import facturx
import pikepdf
import pytest
from conftest import DATA
from hypothesis import given, settings
from hypothesis import strategies as st

from invoicepipe import checks, einvoice
from invoicepipe.einvoice import NotAnEInvoice, parse
from invoicepipe.extract import structured
from invoicepipe.ground import ground
from invoicepipe.reader import Limits, Unreadable, read, sniff
from synth.einvoice import attach, cii, ubl
from synth.invoices import Spec, build

SPECS = [Spec("x", "x", layout, seed=seed, discount=seed % 2 == 0, shipping=seed % 3 == 0, po=seed % 2 == 1, credit=seed % 5 == 0) for seed in range(1, 9) for layout in ("L05", "L11", "L04", "L06")]


def printed(inv) -> dict:
    money = lambda x: f"{x:.2f}" if x else None
    return {"vendor_name": inv.vendor.name, "vendor_tax_id": inv.vendor.tax_id, "invoice_number": inv.number, "issue_date": str(inv.issue_date), "due_date": str(inv.due_date) if inv.due_date else None,
            "currency": inv.currency, "po_number": inv.po_number, "subtotal": money(inv.subtotal), "discount": money(inv.discount), "shipping": money(inv.shipping),
            "tax_total": f"{inv.tax_total:.2f}", "total": money(inv.total), "bank_account": inv.bank_account}


@pytest.mark.parametrize("make", [cii, ubl])
def test_the_generated_files_follow_the_official_schema_and_are_read_back(make):
    for spec in SPECS:
        inv = build(spec)
        data = make(inv)
        facturx.xml_check_xsd(data)
        found = parse(data)
        assert found["fields"] == printed(inv) and found["problems"] == [], spec
        assert found["doc_type"] == ("credit_note" if spec.credit else "invoice")
        assert [(x["description"], Decimal(x["quantity"]), x["unit_price"], x["amount"]) for x in found["lines"]] == [(x.description, x.quantity, f"{x.unit_price:.2f}", f"{x.amount:.2f}") for x in inv.lines]
        assert [(Decimal(t["rate"]), Decimal(t["base"]), Decimal(t["amount"])) for t in found["taxes"]] == [(t.rate, t.base, t.amount) for t in inv.taxes]


@pytest.mark.parametrize("make", [cii, ubl])
def test_a_file_without_a_page_gets_one_and_passes_the_same_checks(make, world, tmp_path):
    from datetime import date

    for spec in SPECS:
        inv = build(spec)
        if inv.po_number:
            continue
        doc = read(make(inv), Limits(), tmp_path)
        assert (tmp_path / f"page-{len(doc.pages)}.jpg").is_file() and structured.usable(doc)
        vendor = world.vendor(inv.vendor.id)
        ext = ground(structured.answer(doc), doc, checks.hints_for(vendor))
        assert {path: x.status for path, x in ext.all() if x.status not in ("confirmed", "missing")} == {}, spec
        assert all(x.places for _, x in ext.all() if x.value is not None)
        results = checks.run(ext, doc, vendor, None, world.books(), "x", date(2026, 12, 22))
        assert [c.message for c in results if not c.ok] == [], spec


def test_another_reader_finds_the_same_values():
    """The factur-x library, written by others, reads the generated files as this project does."""
    for make in (cii, ubl):
        inv = build(Spec("x", "x", "L05", seed=3))
        other = str(facturx.parse_ubl_cii_xml(make(inv)))
        for value in (inv.number, inv.vendor.name, inv.bank_account, *(x.description for x in inv.lines)):
            assert value in other, (make.__name__, value)


# The page and the data


def hybrid(tmp_path, account=None, change=None):
    inv = build(Spec("S-13", "sample", "L05", seed=9013))
    data = cii(inv, account)
    if change:
        assert change[0] in data
        data = data.replace(*change)
    return inv, attach((DATA / "samples" / "S-13.pdf").read_bytes(), data)


def judged(pdf: bytes, world, inv):
    from datetime import date

    doc = read(pdf, Limits())
    vendor = world.vendor(inv.vendor.id)
    ext = ground(structured.answer(doc), doc, checks.hints_for(vendor))
    results = checks.run(ext, doc, vendor, None, world.books(), "x", date(2026, 12, 22))
    return checks.route(results), {c.code for c in results if not c.ok}, ext


def test_page_and_data_agree(tmp_path, world):
    inv, pdf = hybrid(tmp_path)
    route, failed, ext = judged(pdf, world, inv)
    assert (route, failed) == ("ready", set())
    assert all(x.status == "confirmed" and x.places for _, x in ext.all() if x.value is not None)


@pytest.mark.parametrize(("old", "new"), [
    (b"<ram:GrandTotalAmount>4125.34", b"<ram:GrandTotalAmount>9125.34"), (b"RE-2026-4473", b"RE-2026-4474"), (b"20260804</udt:DateTimeString></ram:IssueDateTime>", b"20260805</udt:DateTimeString></ram:IssueDateTime>"),
    (b"Nordquarl Stahlbau GmbH", b"Nordquart Stahlbau GmbH"), (b"<ram:InvoiceCurrencyCode>EUR", b"<ram:InvoiceCurrencyCode>USD"),
])
def test_any_difference_that_matters_is_high_risk(tmp_path, world, old, new):
    inv, pdf = hybrid(tmp_path, change=(old, new))
    route, failed, _ = judged(pdf, world, inv)
    assert route == "high_risk" and "einvoice_differs" in failed


def test_another_account_in_the_data_is_high_risk(tmp_path, world):
    from synth.world import iban

    inv, pdf = hybrid(tmp_path, account=iban("FAKE", "55500000000555"))
    route, failed, _ = judged(pdf, world, inv)
    assert route == "high_risk" and "einvoice_differs" in failed


def test_the_account_on_the_page_is_shown_next_to_the_one_in_the_data(tmp_path, world):
    from datetime import date

    from synth.world import iban

    inv, pdf = hybrid(tmp_path, account=iban("FAKE", "55500000000555"))
    doc = read(pdf, Limits())
    vendor = world.vendor(inv.vendor.id)
    results = checks.run(ground(structured.answer(doc), doc, checks.hints_for(vendor)), doc, vendor, None, world.books(), "x", date(2026, 12, 22))
    check = next(c for c in results if c.code == "einvoice_differs")
    printed = inv.bank_account.replace(" ", "")
    assert check.compare[0][1].endswith("0555") and check.compare[1] == ["On the page", f"{printed[:4]} … {printed[-4:]}"]
    place = check.places[0]
    on_it = [w.text for w in doc.words if w.page == place["page"] and place["x0"] - 1e-4 <= w.x0 and w.x1 <= place["x1"] + 1e-4 and abs(w.y0 - place["y0"]) < 0.005]
    assert "".join(on_it).endswith(printed)


def test_unusable_data_does_not_stop_the_invoice_but_sends_it_to_a_person(world):
    pdf = attach((DATA / "samples" / "S-02.pdf").read_bytes(), b"<?xml version='1.0'?><note>hello</note>")
    doc = read(pdf, Limits())
    assert "error" in doc.einvoice and not structured.usable(doc) and len(doc.words) > 50


def test_other_attachments_are_not_opened():
    pdf = attach((DATA / "samples" / "S-02.pdf").read_bytes(), cii(build(SPECS[0])), name="invoice-copy.xml")
    assert read(pdf, Limits()).einvoice is None


def test_prepaid_and_odd_documents_are_pointed_out():
    data = cii(build(Spec("x", "x", "L05", seed=3)))
    paid = data.replace(b"<ram:DuePayableAmount>", b"<ram:TotalPrepaidAmount>10.00</ram:TotalPrepaidAmount><ram:DuePayableAmount>")
    assert "paid in advance" in parse(paid)["problems"][0]
    assert "is not an invoice" in parse(data.replace(b"<ram:TypeCode>380", b"<ram:TypeCode>231"))["problems"][0]


# Hostile files

DOCTYPE = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]><Invoice>&b;</Invoice>'
OUTSIDE = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><Invoice><ID>&e;</ID></Invoice>'


@pytest.mark.parametrize(("data", "says"), [
    (DOCTYPE, "document type"), (OUTSIDE, "document type"), (b'<?xml version="1.0"?><!DOCTYPE Invoice SYSTEM "http://x.example/y.dtd"><Invoice/>', "document type"),
    (b"<?xml version='1.0'?><Invoice>", "damaged"), (b"<?xml version='1.0'?><svg/>", "not an e-invoice"), (b"<?xml version='1.0'?><Invoice/>", "not an e-invoice"),
    (b"<?xml version='1.0' encoding='nonsense'?><Invoice/>", "damaged"), (b"<Invoice>" + b"<a/>" * 70_000 + b"</Invoice>", "too large"), (b"<Invoice>" + b" " * (6 * 1024 * 1024), "too large"),
])
def test_hostile_and_broken_files_are_refused_with_a_reason(data, says):
    with pytest.raises(NotAnEInvoice, match=says):
        parse(data)
    with pytest.raises(Unreadable, match=says):
        read(data, Limits())


@settings(max_examples=150, deadline=None)
@given(st.data())
def test_damaged_values_never_crash_the_reader(data):
    whole = ubl(build(SPECS[0]))
    at = data.draw(st.integers(200, len(whole) - 20))
    broken = whole[:at] + data.draw(st.binary(max_size=6)) + whole[at + data.draw(st.integers(0, 12)) :]
    try:
        found = parse(broken)
        einvoice.draw(found)
    except NotAnEInvoice:
        pass


def test_xml_is_recognised_by_its_content():
    assert sniff(ubl(build(SPECS[0]))) == "xml" and sniff(b"\xef\xbb\xbf<?xml version='1.0'?><x/>") == "xml"
    assert sniff(b"<script>alert(1)</script>") is None and sniff(b"<html>") is None


def test_attached_files_are_deterministic():
    a = hybrid(None)[1]
    assert a == hybrid(None)[1]
    with pikepdf.open(io.BytesIO(a)) as pdf:
        assert list(pdf.attachments) == ["factur-x.xml"]
