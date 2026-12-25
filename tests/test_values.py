from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from invoicepipe import values as v

amounts = st.integers(-10**9, 10**9).map(lambda n: Decimal(n) / 100)


@pytest.mark.parametrize(("text", "value"), [
    ("$1,234.50", "1234.50"), ("1.234,50 €", "1234.50"), ("-SGD 12.00", "-12.00"), ("(£80.00)", "-80.00"), ("S$0.99", "0.99"),
    ("−$5.00", "-5.00"), ("1234.50", "1234.50"), ("USD 1,000,000.00", "1000000.00"), ("0,07 €", "0.07"),
])
def test_amounts_are_read(text, value):
    assert v.parse_money(text) == Decimal(value)


@pytest.mark.parametrize("text", [
    "", "$", "12", "1,250", "1.250", "$1.596.65", "$12.65214", "1,23,4.50", "12.5", "1 234.50", "SS959.67", "-(5.00)", "(-5.00)", "1,2345.00",
    "0,123.45", "1..00", "12.00.", "l2.00", "12.OO", "\u0661\u0662.\u0660\u0660", "NaN", "1e5.00", "--5.00", "5.00-", "12,34.50",
])
def test_text_that_breaks_its_own_format_is_not_guessed(text):
    assert v.parse_money(text) is None


@pytest.mark.parametrize(("text", "value"), [
    ("S287.20", "287.20"), ("SS86.37", "86.37"), ("-SS9.90", "-9.90"), ("$1.142,920.00", "1142920.00"), ("£1.596.65", "1596.65"),
    ("·£171.15", "-171.15"), ("S1,217,209.80", "1217209.80"), ("1,596,65 €", "1596.65"),
])
def test_a_misread_sign_can_be_repaired_when_the_digits_look_whole(text, value):
    assert v.parse_money(text) is None and v.repair_money(text) == Decimal(value)


@pytest.mark.parametrize("text", [
    "", "S", "SSS5.00", "$S71.50", "$12.65214", "1,23,4.50", "12.5", "1 234.50", "l2.00", "12.OO", "0,123.45", "S 1 2.00", "KC5.00", "1,2345.00", "\u0661\u0662.\u0660\u0660",
])
def test_damaged_digits_are_not_repaired(text):
    assert v.repair_money(text) is None


@given(amounts, st.sampled_from(["$", "£", "S$", ""]))
def test_a_repair_never_changes_an_amount_that_can_be_read(value, sign):
    assert v.repair_money(("-" if value < 0 else "") + f"{sign}{abs(value):,.2f}") == value


@given(amounts, st.sampled_from(["en", "de"]), st.sampled_from(["", "$", "£", "S$", "EUR "]))
def test_every_printed_amount_reads_back(value, style, sign):
    text = f"{abs(value):,.2f}"
    if style == "de":
        text = text.translate(str.maketrans(",.", ".,"))
    assert v.parse_money(("-" if value < 0 else "") + sign + text) == value


@given(st.text(max_size=30))
def test_no_text_crashes_a_parser(text):
    for parser in (v.parse_money, v.repair_money, v.letter_for_sign, v.parse_quantity, v.parse_rate, v.parse_date, v.parse_currency, v.normal_account, v.normal_number, v.clean):
        parser(text)


@pytest.mark.parametrize(("text", "value"), [("8.875%", "8.875"), ("19 %", "19"), ("7,5 %", "7.5"), ("(6.5%)", "6.5"), ("0%", "0")])
def test_rates(text, value):
    assert v.parse_rate(text) == Decimal(value)


@pytest.mark.parametrize(("text", "day_first", "expected"), [
    ("11/04/2026", False, date(2026, 11, 4)), ("11/04/2026", True, date(2026, 4, 11)), ("14.11.2026", None, date(2026, 11, 14)),
    ("Nov 4, 2026", None, date(2026, 11, 4)), ("4 November 2026", None, date(2026, 11, 4)), ("04-Nov-26", None, date(2026, 11, 4)),
    ("2026-11-04", None, date(2026, 11, 4)), ("4. März 2026", None, date(2026, 3, 4)), ("25/12/2026", None, date(2026, 12, 25)),
    ("Aug 6.2026", None, date(2026, 8, 6)), ("14 Aug 2026.", None, date(2026, 8, 14)), ("23Sep 2026", None, date(2026, 9, 23)),
    ("Sep 15. 2026", None, date(2026, 9, 15)), ("Issued10 Oct 2026", None, date(2026, 10, 10)), ("Due:10/11/2026", True, date(2026, 11, 10)),
])
def test_dates(text, day_first, expected):
    assert v.parse_date(text, day_first) == (expected, False)


def test_a_date_with_two_meanings_is_not_guessed():
    assert v.parse_date("11/04/2026") == (None, True)


@pytest.mark.parametrize("text", ["31/02/2026", "32.01.2026", "2026-13-01", "Foo 4, 2026", "2026", "4/2026", "Aug 62026", "Aug6, 2026", "Oct10 2026", "Rev2 10 Oct 2026", "Aug10/11/2026"])
def test_impossible_dates(text):
    assert v.parse_date(text, True)[0] is None


def test_every_single_slip_in_an_account_number_breaks_its_check_digits():
    good = "XX88TEST00000000003003"
    assert v.account_checksum_ok(good)
    for i, old in enumerate(good):
        for new in "0123456789" if old.isdigit() else "ABCXYZ":
            if new != old:
                assert not v.account_checksum_ok(good[:i] + new + good[i + 1 :])


def test_copies_of_a_number_compare_equal():
    same = {v.normal_number(x) for x in ("INV-2026-0041", "inv 2026 41", "INV/2026/0041", "INV.2026-041")}
    assert len(same) == 1
    assert v.normal_number("INV-2026-0041") != v.normal_number("INV-2026-0014")
    assert v.normal_number("A1-23") != v.normal_number("A12-3")
