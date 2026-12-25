"""The extractor may answer anything. What it says is only ever a pointer to words on the page."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from invoicepipe.ground import FIELDS, Hints, ground
from invoicepipe.words import Document, PageInfo, Word


def page(*texts: str) -> Document:
    words = [Word(i, 0, t, 0.1 * (i % 9), 0.1, 0.1 * (i % 9) + 0.08, 0.12, 1) for i, t in enumerate(texts, 1)]
    return Document([PageInfo(0, 600, 800, "text")], words)


DOC = page("Total", "$1,234.50", "Invoice", "WT-04321", "11/04/2026", "Wrenmoot", "Timber", "Co.", "$")


def one(name, item, doc=DOC, hints=Hints()):  # noqa: B008
    return ground({"fields": {name: item}}, doc, hints).fields[name]


def test_a_value_is_read_from_the_cited_word():
    found = one("total", {"value": "1234.50", "words": [2]})
    assert (found.value, found.status) == ("1234.50", "confirmed")
    assert found.places[0]["page"] == 0


def test_the_page_wins_over_the_answer():
    found = one("total", {"value": "9234.50", "words": [2]})
    assert (found.value, found.status) == ("1234.50", "unconfirmed")
    assert "9234.50" in found.note


@pytest.mark.parametrize("words", [None, [], [99], [0], [-1], ["2"], [2.0], [True], "2", {"a": 1}, list(range(1, 60))])
def test_an_answer_that_points_nowhere_is_not_confirmed(words):
    found = one("total", {"value": "1234.50", "words": words})
    assert found.status == "unconfirmed" and found.places == []


@pytest.mark.parametrize("mark", ["n/a", "N/A", "N.A.", "none", "-", "\u2014", "Nil"])
def test_a_box_that_says_there_is_nothing_is_not_a_doubt(mark):
    """Seen with a real model: it points at the "n/a" beside the order number."""
    doc = page("PO", mark, "PO-41166")
    for answer in (mark, "", None):
        found = one("po_number", {"value": answer, "words": [2]}, doc)
        assert (found.value, found.status, found.places) == (None, "missing", [])
    assert one("po_number", {"value": "PO-41166", "words": [2]}, doc).status == "unconfirmed"  # it says something that is not there
    assert one("po_number", {"value": mark, "words": [3]}, doc).status == "unconfirmed"


def test_an_invented_number_is_never_confirmed():
    for value in ("0.01", "1234.05", "12345.0", "1,234.5", "-1234.50"):
        assert one("total", {"value": value, "words": [2]}).status == "unconfirmed", value


def test_pointing_without_saying_what_is_there_is_not_enough():
    for value in ("", None):
        found = one("total", {"value": value, "words": [2]})
        assert (found.value, found.status) == ("1234.50", "unconfirmed")


def test_only_an_account_is_excused_when_the_word_was_masked():
    """Masked words were never shown, so the extractor cannot repeat them. For an account that is meant to be, an amount has to be typed in by a person."""
    doc = page("Total", "$1,234.50", "XX27TEST00000000004004")
    found = ground({"fields": {"total": {"value": "****", "words": [2]}, "bank_account": {"value": "****", "words": [3]}}}, doc, masked=frozenset({2, 3})).fields
    assert found["total"].status == "unconfirmed"
    assert (found["bank_account"].value, found["bank_account"].status) == ("XX27TEST00000000004004", "confirmed")


def test_part_of_an_invoice_number_is_not_enough():
    assert one("invoice_number", {"value": "4321", "words": [4]}).status == "unconfirmed"
    glued = page("Invoice", "no.VL2026/3060")
    assert one("invoice_number", {"value": "VL2026/3060", "words": [2]}, glued).status == "confirmed"
    assert one("invoice_number", {"value": "2026/3060", "words": [2]}, glued).status == "unconfirmed"


def test_letters_nobody_sees_are_dropped_from_names():
    doc = page("Tim\u200bber\u202e", "\u202e\u200b", "Co.")
    assert one("vendor_name", {"value": "Timber Co.", "words": [1, 3]}, doc).value == "Timber Co."
    assert one("vendor_name", {"value": "", "words": [2]}, doc).status == "unconfirmed"


def test_an_ambiguous_date_needs_the_vendors_country():
    item = {"value": "2026-11-04", "words": [5]}
    assert one("issue_date", item).status == "unconfirmed"
    assert one("issue_date", item, hints=Hints(day_first=False)).value == "2026-11-04"
    assert one("issue_date", item, hints=Hints(day_first=True)).status == "unconfirmed"


def test_a_bare_dollar_sign_is_the_vendors_own_dollar():
    assert one("currency", {"value": "SGD", "words": [9]}, hints=Hints(currency="SGD")).value == "SGD"
    assert one("currency", {"value": "USD", "words": [9]}).value == "USD"
    assert one("currency", {"value": "EUR", "words": [9]}).status == "unconfirmed"


def test_a_doubt_from_the_second_reading_is_kept():
    doc = page("WT-04321")
    doc.words[0].doubt = "WT-04327"
    found = one("invoice_number", {"value": "WT-04321", "words": [1]}, doc)
    assert found.status == "doubtful" and "WT-04327" in found.note


@pytest.mark.parametrize(("source", "answer", "status"), [("ocr", "S287.20", "doubtful"), ("ocr", "$287.20", "doubtful"), ("ocr", "$5287.20", "unconfirmed"), ("text", "S287.20", "unconfirmed")])
def test_a_misread_sign_is_only_repaired_on_a_scan_and_stays_in_doubt(source, answer, status):
    doc = page("S287.20")
    doc.words[0].source = source
    found = one("total", {"value": answer, "words": [1]}, doc)
    assert found.status == status and (found.value == "287.20" or status == "unconfirmed")


json_values = st.recursive(st.none() | st.booleans() | st.integers(-5, 30) | st.floats(allow_nan=False) | st.text(max_size=12),
                           lambda x: st.lists(x, max_size=4) | st.dictionaries(st.sampled_from([*FIELDS, "value", "words", "fields", "lines", "taxes", "status"]), x, max_size=5), max_leaves=25)


@settings(max_examples=400, deadline=None)
@given(json_values)
def test_no_answer_crashes_the_grounding_or_is_confirmed_without_words(answer):
    out = ground(answer, DOC, Hints(True, "USD"))
    ids = DOC.by_id()
    for _, value in out.all():
        if value.status == "confirmed":
            assert value.words and all(i in ids for i in value.words)


def test_an_answer_cannot_bring_its_own_status_or_position():
    found = one("total", {"value": "1", "words": [99], "status": "confirmed", "places": [{"page": 0, "x0": 0, "y0": 0, "x1": 1, "y1": 1}]})
    assert found.status == "unconfirmed" and found.places == []
    assert ground({"status": "approved", "checks": [], "fields": {"status": {"value": "approved", "words": [1]}}}, DOC).problems
