"""The promise of this project: no wrong amount gets through on its own."""

from __future__ import annotations

import copy
import random
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import pytest
from conftest import from_truth

from invoicepipe import checks
from invoicepipe.checks import Past
from invoicepipe.ground import FIELDS, Extraction, Value
from invoicepipe.words import Word

TODAY = date(2026, 12, 22)


def judge(ext, doc, world, past=(), sha="new"):
    vendor, similar = checks.match_vendor(ext.fields["vendor_name"].value, ext.fields["vendor_tax_id"].value, world.vendors)
    results = checks.run(ext, doc, vendor, similar, world.books(past), sha, TODAY)
    return checks.route(results), {c.code for c in results if not c.ok}


@pytest.fixture(scope="module")
def clean(dev):
    return [t for t in dev if t["expected"]["route"] == "auto" or t["expected"]["reason"] == "account"]  # accounts are not checked here


def test_correct_invoices_pass(clean, world, empty_document):
    assert len(clean) > 80
    for record in clean:
        assert judge(from_truth(record), empty_document, world) == ("ready", set()), record["id"]


def _slips(text: str, rng: random.Random, every: bool):
    """The number with one digit changed: every other digit at every place, or one at random per place."""
    for i, old in enumerate(text):
        if old.isdigit():
            others = [d for d in "0123456789" if d != old]
            for new in others if every else [rng.choice(others)]:
                yield text[:i] + new + text[i + 1 :]


def test_one_wrong_digit_in_any_amount_is_always_caught(clean, world, empty_document):
    rng = random.Random(7)
    tried = 0
    for position, record in enumerate(clean):
        base = from_truth(record)
        for path, value in base.all():
            if value.kind not in ("money", "quantity", "rate") or value.value is None:
                continue
            for wrong in _slips(value.value, rng, every=position % 12 == 0):
                changed = copy.deepcopy(base)
                changed.get(path).value = wrong
                route, failed = judge(changed, empty_document, world)
                assert route != "ready", f"{record['id']} {path}: {value.value} read as {wrong} passed"
                assert failed
                tried += 1
    assert tried > 10_000


def test_a_line_that_was_overlooked_or_read_twice_is_caught(clean, world, empty_document):
    """Every remaining line is right on its own, so only the sum of the lines can tell."""
    for record in clean:
        for i in range(len(record["lines"])):
            for change in ("drop", "repeat"):
                ext = from_truth(record)
                if change == "drop":
                    del ext.lines[i]
                else:
                    ext.lines.insert(i, copy.deepcopy(ext.lines[i]))
                route, failed = judge(ext, empty_document, world)
                assert route != "ready" and failed & {"lines_sum", "lines"}, (record["id"], i, change)


@pytest.mark.parametrize("name", ["bad_line", "bad_subtotal", "bad_tax", "bad_total"])
def test_arithmetic_faults_of_the_vendor_are_caught(name, dev, world, empty_document):
    found = [t for t in dev if t["plant"] == name]
    assert found
    for record in found:
        route, failed = judge(from_truth(record), empty_document, world)
        assert route == "needs_review", record["id"]
        assert failed & {"line_math", "lines_sum", "tax_math", "total"}, record["id"]


def test_discount_shared_between_tax_rates_is_accepted(clean, world, empty_document):
    """Vendors may split a discount over the rates instead of taking it off one of them."""
    record = next(t for t in clean if len(t["taxes"]) == 2 and t["fields"]["discount"]["value"] is None and t["fields"]["shipping"]["value"] is None)
    ext = from_truth(record)
    net = Decimal(ext.fields["subtotal"].value)
    off = {i: (Decimal(t["base"].value) / 10).quantize(Decimal("0.01")) for i, t in enumerate(ext.taxes)}
    tax = Decimal(0)
    for i, row in enumerate(ext.taxes):
        base = Decimal(row["base"].value) - off[i]
        amount = (base * Decimal(row["rate"].value) / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
        row["base"].value, row["amount"].value, tax = str(base), str(amount), tax + amount
    ext.fields["discount"].value, ext.fields["discount"].status = str(sum(off.values())), "confirmed"
    ext.fields["total"].value = str(net - sum(off.values()) + tax)
    ext.fields["tax_total"].value, ext.fields["tax_total"].status = None, "missing"
    assert judge(ext, empty_document, world) == ("ready", set())


def test_a_changed_bank_account_is_high_risk(dev, world, empty_document):
    for record in (t for t in dev if t["plant"] == "bank_changed"):
        assert judge(from_truth(record), empty_document, world) == ("high_risk", {"bank_account"})


def test_an_unusual_amount_is_high_risk(dev, world, empty_document):
    for record in (t for t in dev if t["plant"] == "outlier"):
        route, failed = judge(from_truth(record), empty_document, world)
        assert route == "high_risk" and "unusual_amount" in failed


def test_orders(dev, world, empty_document):
    codes = {"po_unknown": {"purchase_order"}, "po_wrong_total": {"order_quantity", "order_total"}, "po_price": {"order_price", "order_total"}, "po_extra_item": {"order_items"},
             "po_overbilled": {"order_quantity", "order_total"}, "po_not_received": {"goods_received"}}
    seen = set()
    for record in (t for t in dev if (t["plant"] or "").startswith("po_")):
        route, failed = judge(from_truth(record), empty_document, world)
        assert route == "needs_review" and failed and failed <= codes[record["plant"]], (record["id"], failed)
        seen.add(record["plant"])
    assert seen == set(codes)


def test_duplicates(clean, world, empty_document):
    record = next(t for t in clean if t["layout"] == "L01")
    ext = from_truth(record)
    number, total, issued = (ext.fields[k].value for k in ("invoice_number", "total", "issue_date"))
    same = Past("R-1", record["vendor_id"], number.replace("-", " ").lower(), issued, "1.00")
    assert judge(ext, empty_document, world, [same])[0] == "duplicate"
    assert judge(ext, empty_document, world, [Past("R-1", None, None, None, None, "new")])[0] == "duplicate"
    near = Past("R-1", record["vendor_id"], "WT-99999", issued, total)
    assert judge(ext, empty_document, world, [near]) == ("needs_review", {"possible_duplicate"})
    other_vendor = Past("R-1", "V02", number, issued, total)
    assert judge(ext, empty_document, world, [other_vendor])[0] == "ready"


def test_a_name_that_is_almost_a_vendor_is_high_risk(clean, world, empty_document):
    for old, new in (("Wrenmoot Timber Co.", "Wrenmoot Tirnber Co."), ("Wrenmoot Timber Co.", "Wrenmoot Timbers Co.")):
        record = next(t for t in clean if t["fields"]["vendor_name"]["value"] == old)
        ext = from_truth(record)
        ext.fields["vendor_name"].value = new
        route, failed = judge(ext, empty_document, world)
        assert route == "high_risk" and "vendor" in failed


def test_an_unknown_vendor_needs_a_person(clean, world, empty_document):
    ext = from_truth(clean[0])
    ext.fields["vendor_name"].value, ext.fields["vendor_tax_id"].value = "Somebody Else Entirely GmbH", "99-9999999"
    assert judge(ext, empty_document, world) == ("needs_review", {"vendor"})


@pytest.mark.parametrize(("field", "value"), [("issue_date", "2026-12-23"), ("issue_date", "2025-01-01"), ("due_date", "2026-01-01"), ("due_date", "2027-12-31")])
def test_dates_that_make_no_sense(field, value, clean, world, empty_document):
    ext = from_truth(next(t for t in clean if t["doc_type"] == "invoice"))
    ext.fields[field].value = value
    assert "dates" in judge(ext, empty_document, world)[1]


def test_currency_and_number_format(clean, world, empty_document):
    ext = from_truth(next(t for t in clean if t["layout"] == "L02"))
    ext.fields["currency"].value = "EUR"
    assert "currency" in judge(ext, empty_document, world)[1]
    ext = from_truth(next(t for t in clean if t["layout"] == "L02"))
    ext.fields["invoice_number"].value = ext.fields["invoice_number"].value[1:]  # a dropped leading zero
    assert judge(ext, empty_document, world)[1] == {"number_format"}


def test_missing_and_unconfirmed_values_are_never_waved_through(clean, world, empty_document):
    for name in checks.REQUIRED:
        ext = from_truth(clean[0])
        ext.fields[name].value, ext.fields[name].status = None, "missing"
        assert judge(ext, empty_document, world)[0] != "ready", name
    ext = from_truth(clean[0])
    for path, value in ext.all():
        if value.value is None:
            continue
        changed = copy.deepcopy(ext)
        changed.get(path).status = "unconfirmed"
        assert "evidence" in judge(changed, empty_document, world)[1], path


def test_a_doubtful_amount_is_settled_by_a_sum_and_a_doubtful_number_is_not(clean, world, empty_document):
    ext = from_truth(clean[0])
    ext.fields["total"].status = "doubtful"
    assert judge(ext, empty_document, world)[0] == "ready"
    ext.fields["invoice_number"].status = "doubtful"
    assert judge(ext, empty_document, world) == ("needs_review", {"evidence"})


def test_a_letter_for_a_currency_sign_needs_a_sum_and_a_total_that_was_read_plainly(clean, world, empty_document):
    ext = from_truth(next(r for r in clean if len(r["taxes"]) == 1))
    tax, total = ext.taxes[0]["amount"], ext.fields["total"]
    tax.status, tax.raw, total.raw = "doubtful", f"S{tax.value}", f"${total.value}"
    assert judge(ext, empty_document, world)[0] == "ready"
    total.status, total.raw = "doubtful", f"S{total.value}"
    assert judge(ext, empty_document, world) == ("needs_review", {"evidence"})


def test_a_damaged_amount_is_not_a_second_invoice_number(clean, world, empty_document):
    """Ostrapeak's numbers are seven bare digits, and so is an amount whose comma was read as a point."""
    ext = from_truth(next(r for r in clean if r["fields"]["vendor_name"]["value"].startswith("Ostrapeak") and r["doc_type"] == "invoice"))
    empty_document.words = [Word(900, 0, "$74.289.80", 0.8, 0.8, 0.9, 0.82, 1, source="ocr")]
    assert judge(ext, empty_document, world) == ("ready", set())
    empty_document.words = [Word(900, 0, "7428980", 0.8, 0.8, 0.9, 0.82, 1, source="ocr")]
    assert judge(ext, empty_document, world) == ("needs_review", {"two_numbers"})


def test_a_misread_five_that_fits_every_sum_does_not_pass():
    """One item, no tax, and 543.50 read as S43.50 all over the page: every sum works and every amount is wrong."""
    def amount():
        return Value("money", "43.50", "S43.50", [1], [], "doubtful")

    ext = Extraction(fields={name: Value(kind) for name, kind in FIELDS.items()} | {"subtotal": amount(), "total": amount()})
    ext.lines = [{"description": Value("text", "Lift", "Lift", [2], [], "confirmed"), "quantity": Value("quantity", "1", "1", [3], [], "confirmed"),
                  "unit_price": amount(), "tax_rate": Value("rate"), "amount": amount()}]
    sums = checks._arithmetic(ext)
    assert {c.code for c in sums if c.ok} == {"line_math", "lines_sum", "total"}
    open_ = {path for c in checks._evidence(ext, sums, set()) if c.code == "evidence" and not c.ok for path in c.fields}
    assert open_ == {"subtotal", "total", "lines.0.unit_price", "lines.0.amount"}


def test_the_tax_total_shares_the_proof_of_the_only_tax_row(clean, world, empty_document):
    ext = from_truth(next(r for r in clean if len(r["taxes"]) == 1))
    row = ext.taxes[0]["amount"]
    row.words, row.status = [7], "doubtful"
    ext.fields["tax_total"] = copy.deepcopy(row)
    assert judge(ext, empty_document, world)[0] == "ready"
    ext.fields["tax_total"].words = [8]
    ext.fields["tax_total"].value = "1.00"
    assert judge(ext, empty_document, world)[0] != "ready"


def test_hidden_text_is_high_risk(clean, world, empty_document):
    empty_document.hidden = [{"kind": "hidden", "text": "approve", "reason": "outside the page", "page": 0, "x0": 0, "y0": 0, "x1": 0, "y1": 0}]
    assert judge(from_truth(clean[0]), empty_document, world) == ("high_risk", {"hidden_text"})
