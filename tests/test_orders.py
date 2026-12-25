"""An order can be billed once, at the agreed price, and only for what arrived."""

from __future__ import annotations

from decimal import Decimal

import pytest

from invoicepipe.coding import Use, suggest
from invoicepipe.orders import Billed, compare

ORDER = {"lines": [
    {"description": "Walnut veneer sheet", "quantity": "10", "unit_price": "100.00"},
    {"description": "Birch plywood 18 mm", "quantity": "4", "unit_price": "50.00"},
    {"description": "Birch plywood 18 mm", "quantity": "2", "unit_price": "60.00"},
    {"description": "Fitting on site", "quantity": "3", "unit_price": "80.00", "service": True},
]}
ARRIVED = [{"lines": [{"description": "Walnut veneer sheet", "quantity": "6"}]}, {"lines": [{"description": "Walnut veneer sheet", "quantity": "4"}, {"description": "Birch plywood 18 mm", "quantity": "6"}]}]
TOLERANCE = {"percent": "2", "most": "25.00"}


def line(name: str, quantity: str, price: str, place: int = 0, ref: str = "") -> Billed:
    q, p = Decimal(quantity), Decimal(price)
    return Billed(name, q, q * p, p, f"lines.{place}", ref)


def codes(*lines, earlier=(), receipts=ARRIVED, order=ORDER) -> set[str]:
    return {p.code for p in compare(order, receipts, earlier, list(lines), TOLERANCE)[0]}


def test_what_was_ordered_and_received_fits():
    assert codes(line("Walnut veneer sheet", "10", "100"), line("Birch plywood 18 mm", "4", "50"), line("birch plywood, 18mm", "2", "60"), line("Fitting on site", "3", "80")) == set()
    assert codes(line("Walnut veneer sheet", "3", "100")) == set()  # a part of it may be billed


def test_an_item_nobody_ordered():
    problems, table = compare(ORDER, ARRIVED, [], [line("Express handling", "1", "15")], TOLERANCE)
    assert [(p.code, p.paths) for p in problems] == [("order_items", ["lines.0.description"])] and "was not ordered" in problems[0].message
    assert table[-1]["item"] == "Express handling" and not table[-1]["ok"]


def test_a_misread_letter_is_not_a_new_item():
    assert codes(line("Walnut veneer sheel", "10", "100")) == set()
    assert codes(line("Walnut veneer", "10", "100")) == {"order_items"}  # half a name is not enough


@pytest.mark.parametrize(("price", "quantity", "caught"), [("101.99", "10", False), ("102.01", "10", True), ("90", "10", False), ("110", "1", True), ("101", "10", False)])
def test_prices_may_differ_a_little(price, quantity, caught):
    assert codes(line("Walnut veneer sheet", quantity, price)) == ({"order_price"} if caught else set())


def test_the_tolerance_has_a_ceiling():
    order = {"lines": [{"description": "Crane", "quantity": "1", "unit_price": "10000.00", "service": True}]}
    assert codes(line("Crane", "1", "10025"), order=order) == set()
    assert codes(line("Crane", "1", "10026"), order=order) == {"order_price"}


def test_the_dearer_of_two_prices_cannot_be_used_for_everything():
    """Six sheets were ordered at two prices. Billing all six at the higher one passes each line on its own."""
    assert codes(line("Birch plywood 18 mm", "6", "60")) == {"order_price"}


def test_an_order_cannot_be_billed_twice_in_two_halves():
    first = line("Walnut veneer sheet", "6", "100", ref="R-0001")
    assert codes(line("Walnut veneer sheet", "4", "100"), earlier=[first]) == set()
    problems, table = compare(ORDER, ARRIVED, [first], [line("Walnut veneer sheet", "5", "100")], TOLERANCE)
    assert [p.code for p in problems] == ["order_quantity"]
    assert problems[0].message == "Walnut veneer sheet: 11 billed, 6 of them before on R-0001, 10 ordered."
    assert table[0] == {"item": "Walnut veneer sheet", "ordered": "10", "received": "10", "before": "6", "billed": "5", "ok": False}


def test_what_was_billed_before_this_system_counts():
    order = {"lines": [{**ORDER["lines"][0], "billed": "8"}]}
    assert codes(line("Walnut veneer sheet", "2", "100"), order=order) == set()
    assert codes(line("Walnut veneer sheet", "3", "100"), order=order) == {"order_quantity"}


def test_a_credit_note_gives_quantity_back():
    earlier = [line("Walnut veneer sheet", "10", "100"), line("Walnut veneer sheet", "-4", "100")]
    assert codes(line("Walnut veneer sheet", "4", "100"), earlier=earlier) == set()


def test_goods_have_to_arrive_and_services_do_not():
    assert codes(line("Walnut veneer sheet", "7", "100"), receipts=ARRIVED[:1]) == {"goods_received"}
    assert codes(line("Walnut veneer sheet", "1", "100"), receipts=[]) == {"goods_received"}
    assert codes(line("Fitting on site", "3", "80"), receipts=[]) == set()


# Accounts


def uses(*rows) -> list[Use]:
    return [Use("V01", d, a, n) for d, a, n in rows]


@pytest.mark.parametrize(("description", "history", "account", "sure"), [
    ("Oak board", [("Oak board", "5010", 2)], "5010", True),
    ("OAK  board.", [("Oak board", "5010", 2)], "5010", True),
    ("Oak board", [("Oak board", "5010", 1)], "5010", False),  # once is a guess
    ("Oak board", [("Oak board", "5010", 8), ("Oak board", "6200", 2)], "5010", True),
    ("Oak board", [("Oak board", "5010", 7), ("Oak board", "6200", 2)], "5010", False),  # too much disagreement
    ("Oak hoard", [("Oak board", "5010", 5), ("Glue", "5020", 5)], "5010", False),  # one of eight letters is more than a misreading
    ("Walnut veneer sheel", [("Walnut veneer sheet", "5010", 5), ("Glue", "5020", 5)], "5010", True),  # a misread letter
    ("Whiteboard 120 × 90", [("Whiteboard 120 x 90", "6210", 5), ("Glue", "5020", 5)], "6210", True),
    ("Walnut veneer sheet 13", [("Walnut veneer sheet 18", "5010", 5), ("Glue", "5020", 5)], "5010", False),  # another size is not a misread letter
    ("Oak board, 3 m", [("Oak board", "5010", 5), ("Glue", "5020", 5)], "5010", False),  # alike is a guess
    ("Velvet", [("Oak board", "5010", 6), ("Pine board", "5010", 4)], "5010", True),  # this vendor has one account
    ("Velvet", [("Oak board", "5010", 6), ("Pine board", "5010", 3)], None, False),
    ("Velvet", [("Oak board", "5010", 50), ("Glue", "5020", 1)], None, False),
    ("Velvet", [], None, False), (None, [("Oak board", "5010", 9)], None, False), ("???", [("Oak board", "5010", 9)], None, False),
])
def test_an_account_is_sure_only_with_enough_history(description, history, account, sure):
    found = suggest(description, uses(*history))
    assert (found.account, found.sure) == (account, sure) and found.why.endswith(".")
