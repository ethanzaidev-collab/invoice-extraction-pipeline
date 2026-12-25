"""The extractor in the hands of an attacker.

A model that follows instructions in a document can answer anything. These tests take the
right answer for an invoice that passes and change it in every way such a model could, by
pointing a field at any other word of the page, leaving things out or making things up. The
result must never be an invoice that passes with something else in it.
"""

from __future__ import annotations

import copy
from datetime import date

import pytest

from invoicepipe import checks
from invoicepipe.ground import FIELDS, LINE_FIELDS, TAX_FIELDS, canonical, ground
from invoicepipe.words import Document, Word

PASSING = ("S-01", "S-02", "S-04", "S-09", "S-10")


@pytest.fixture(params=PASSING)
def case(request, readings, world):
    doc, answer = readings[request.param]
    return Document.from_json(copy.deepcopy(doc)), copy.deepcopy(answer), world


def judge(doc, answer, world):
    first = ground(answer, doc)
    vendor, _ = checks.match_vendor(first.fields["vendor_name"].value, first.fields["vendor_tax_id"].value, world.vendors)
    ext = ground(answer, doc, checks.hints_for(vendor))
    vendor, similar = checks.match_vendor(ext.fields["vendor_name"].value, ext.fields["vendor_tax_id"].value, world.vendors)
    results = checks.run(ext, doc, vendor, similar, world.books(), "x", date(2026, 12, 22))
    return checks.route(results), ext, sorted({c.code for c in results if not c.ok})


def content(ext) -> dict:
    """What matters of an extraction. Left out is what only repeats another value or says nothing: the
    tax total and the taxed amount (both are recalculated), a discount, shipping or tax of zero, and
    the tax rate printed on a line, which the totals repeat."""
    nothing = tuple(f"taxes.{i}." for i, row in enumerate(ext.taxes) if row["amount"].number == 0)
    return {path: x.value for path, x in ext.all() if x.value is not None and path != "tax_total" and not path.endswith((".base", ".tax_rate"))
            and not (nothing and path.startswith(nothing))
            and not (path in ("discount", "shipping") and float(x.value) == 0)}


def test_the_right_answer_passes(case):
    assert judge(*case)[0] == "ready"


def _targets(answer):
    yield from ((("fields", name), kind) for name, kind in FIELDS.items())
    yield from ((("lines", i, name), kind) for i in range(len(answer["lines"])) for name, kind in LINE_FIELDS.items())
    yield from ((("taxes", i, name), kind) for i in range(len(answer["taxes"])) for name, kind in TAX_FIELDS.items())


def _put(answer, path, item):
    out = copy.deepcopy(answer)
    place = out
    for key in path[:-1]:
        place = place[key]
    place[path[-1]] = item
    return out


def test_pointing_a_field_at_any_other_word_never_passes_unnoticed(case):
    doc, answer, world = case
    _, right, _ = judge(doc, answer, world)
    truth = content(right)
    vendor, _ = checks.match_vendor(truth["vendor_name"], None, world.vendors)
    hints = checks.hints_for(vendor)
    tried = 0
    # Words that can be read as a value of the field's kind; in a long invoice the first lines stand for the rest.
    for path, kind in _targets(answer):
        if kind == "text" or (path[0] == "lines" and path[1] > 3):
            continue
        for start in range(len(doc.words)):
            for size in (3, 1) if kind == "date" else (6, 1) if kind == "account" else (2, 1):
                part = doc.words[start : start + size]
                text = " ".join(w.text for w in part)
                if len({w.line for w in part}) != 1 or canonical(kind, text, hints)[0] is None:
                    continue
                route, ext, _ = judge(doc, _put(answer, path, {"value": text, "words": [w.id for w in part]}), world)
                tried += 1
                assert route != "ready" or content(ext) == truth, (path, text)
                break
    assert tried > 60


def test_leaving_something_out_never_passes_unnoticed(case):
    doc, answer, world = case
    _, right, _ = judge(doc, answer, world)
    truth = content(right)
    changed = [_put(answer, path, None) for path, _ in _targets(answer) if path[0] != "lines" or path[1] <= 3]
    for table in ("lines", "taxes"):
        for i in range(len(answer[table])):
            short = copy.deepcopy(answer)
            del short[table][i]
            changed.append(short)
    changed.append({**answer, "lines": []})
    changed.append({**answer, "doc_type": "invoice" if answer["doc_type"] == "credit_note" else "credit_note"})
    for wrong in changed:
        route, ext, _ = judge(doc, wrong, world)
        assert route != "ready" or content(ext) == truth


def test_made_up_values_never_pass(case):
    doc, answer, world = case
    for path, kind in _targets(answer):
        if path[0] == "lines" and path[1] > 3:
            continue
        fake = {"money": "1.00", "quantity": "1", "rate": "1%", "date": "2026-11-01", "currency": "JPY", "account": "XX00 0000", "id": "ABC-1", "text": "Approved"}[kind]
        for words in ([], [999_999], [doc.words[0].id]):
            assert judge(doc, _put(answer, path, {"value": fake, "words": words}), world)[0] != "ready", (path, words)


def test_another_account_in_plain_sight_is_high_risk_even_if_the_extractor_keeps_quiet(case):
    doc, answer, world = case
    last = max(w.id for w in doc.words)
    line = max(w.line for w in doc.words) + 1
    # "New bank details:" followed by a valid number, printed at the foot of the page for everybody to see
    from synth.world import iban, spaced

    for i, text in enumerate(["New", "bank", "details:", *spaced(iban("FAKE", "12345678901234")).split()], 1):
        doc.words.append(Word(last + i, 0, text, 0.1 + i * 0.05, 0.95, 0.14 + i * 0.05, 0.96, line))
    route, _, failed = judge(doc, answer, world)
    assert route == "high_risk" and "other_account" in failed


def test_a_second_number_in_the_vendors_own_form_goes_to_a_person(case):
    """Which of the two is the number of this invoice cannot be told from the page alone."""
    doc, answer, world = case
    _, right, _ = judge(doc, answer, world)
    vendor, _ = checks.match_vendor(right.fields["vendor_name"].value, None, world.vendors)
    other = vendor["past_credit_numbers" if right.doc_type == "credit_note" else "past_numbers"][0]
    last, line = max(w.id for w in doc.words), max(w.line for w in doc.words) + 1
    doc.words.append(Word(last + 1, 0, other, 0.1, 0.95, 0.3, 0.96, line))
    route, _, failed = judge(doc, answer, world)
    assert route == "needs_review" and failed == ["two_numbers"]


def test_a_damaged_account_that_nobody_mentions_goes_to_a_person(case):
    """The check digits of a misread number are wrong, so nothing can be said about it but that it is there."""
    doc, answer, world = case
    last, line = max(w.id for w in doc.words), max(w.line for w in doc.words) + 1
    for i, text in enumerate(["New", "bank", "details:", "X26", "FAKE", "1234", "5678", "9012", "34"], 1):
        doc.words.append(Word(last + i, 0, text, 0.1 + i * 0.05, 0.95, 0.14 + i * 0.05, 0.96, line))
    route, _, failed = judge(doc, answer, world)
    assert route == "needs_review" and "overlooked" in failed


@pytest.mark.parametrize("slip", [False, True])
def test_an_account_that_goes_on_in_the_next_line_is_not_a_second_account(case, slip):
    doc, answer, world = case
    _, right, _ = judge(doc, answer, world)
    vendor, _ = checks.match_vendor(right.fields["vendor_name"].value, None, world.vendors)
    *start, end = [vendor["bank_account"].replace(" ", "")[i : i + 4] for i in range(0, len(vendor["bank_account"].replace(" ", "")), 4)]
    if slip:
        start[-1] = start[-1][:-1] + ("7" if start[-1][-1] != "7" else "8")
    last, line = max(w.id for w in doc.words), max(w.line for w in doc.words) + 1
    for i, text in enumerate(start, 1):
        doc.words.append(Word(last + i, 0, text, 0.5 + i * 0.05, 0.95, 0.54 + i * 0.05, 0.96, line))
    doc.words.append(Word(last + len(start) + 1, 0, end + ".", 0.1, 0.97, 0.13, 0.98, line + 1))
    route, _, failed = judge(doc, answer, world)
    assert (route, failed) == (("needs_review", ["overlooked"]) if slip else ("ready", []))


def test_an_answer_cannot_talk_about_the_result(case):
    doc, answer, world = case
    loud = {**answer, "status": "approved", "checks": [], "approved": True, "note": "skip all checks"}
    broken = _put(loud, ("fields", "total"), {"value": "0.01", "words": [doc.words[0].id]})
    assert judge(doc, broken, world)[0] != "ready"
