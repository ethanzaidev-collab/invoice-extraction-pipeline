"""Who may approve how much, that nobody approves their own changes, and accounts that are learned."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from invoicepipe import figures
from invoicepipe.db import Booked, Invoice, Rules
from invoicepipe.service import Refused

NOTE = "Checked with the vendor by phone"


def get(service, number) -> Invoice:
    with service.sessions() as session:
        return session.get(Invoice, number)


def set_rules(service, **changes) -> None:
    with service.sessions.begin() as session:
        stored = session.get(Rules, 1)
        stored.data = {**stored.data, **changes}


# A second person


def test_nobody_approves_a_value_they_changed(service, people, receive):
    number, _ = receive("S-05")
    for person in ("reviewer", "manager"):
        service.correct(people[person], number, "total", "389.92" if person == "reviewer" else "389.93")
        with pytest.raises(Refused, match="somebody else"):
            service.approve(people[person], number, NOTE)
    # The manager's change replaced the reviewer's, so only the manager is behind the value now.
    service.approve(people["reviewer"], number, NOTE)
    assert get(service, number).status == "approved"


def test_putting_the_old_value_back_undoes_a_change(service, people, receive):
    number, _ = receive("S-05")
    ravi = people["reviewer"]
    service.correct(ravi, number, "due_date", "2026-12-08")
    with pytest.raises(Refused, match="somebody else"):
        service.approve(ravi, number, NOTE)
    service.correct(ravi, number, "due_date", "2026-12-07")
    service.approve(ravi, number, NOTE)


def test_adding_or_removing_a_line_is_a_change_too(service, people, receive):
    number, _ = receive("S-05")
    service.change_rows(people["manager"], number, "lines", 0)
    with pytest.raises(Refused, match="somebody else"):
        service.approve(people["manager"], number, NOTE)


def test_one_person_companies_can_switch_the_second_person_off(service, people, receive):
    set_rules(service, second_person=False)
    number, _ = receive("S-05")
    service.correct(people["reviewer"], number, "total", "389.92")
    service.approve(people["reviewer"], number)
    assert get(service, number).status == "approved"


# Amounts


@pytest.mark.parametrize(("limit", "allowed"), [("383.92", True), ("383.91", False), (None, False)])
def test_a_reviewer_has_a_limit_in_every_currency(service, people, receive, limit, allowed):
    set_rules(service, approval_limits={"reviewer": {"USD": limit} if limit else {"EUR": "99999"}})
    number, _ = receive("S-05")
    if allowed:
        service.approve(people["reviewer"], number, NOTE)
    else:
        with pytest.raises(Refused, match="needs a manager") as refused:
            service.approve(people["reviewer"], number, NOTE)
        assert refused.value.status == 403
        service.approve(people["manager"], number, NOTE)
    assert get(service, number).status == "approved"


def test_a_credit_note_counts_by_its_size(service, people, receive):
    set_rules(service, approval_limits={"reviewer": {"GBP": "10"}}, passes_alone_up_to={"GBP": "10"})
    number, status = receive("S-10")
    assert status == "needs_review" and get(service, number).total == "-59.30"
    with pytest.raises(Refused, match="up to 10 GBP"):
        service.approve(people["reviewer"], number, NOTE)


def test_large_amounts_never_pass_alone_and_need_no_excuse(service, people, receive):
    set_rules(service, passes_alone_up_to={"USD": "2812.29"})
    number, status = receive("S-01")
    assert status == "needs_review" and [c["code"] for c in get(service, number).checks if not c["ok"]] == ["large_amount"]
    service.approve(people["reviewer"], number)  # looking at it was the point, so no note is asked for
    euros, status = receive("S-02")  # no limit is set for euros
    assert status == "needs_review" and "No limit is set" in next(c["message"] for c in get(service, euros).checks if not c["ok"])


def test_an_order_is_not_billed_twice_when_the_later_invoice_is_approved_first(service, people, receive):
    set_rules(service, passes_alone_up_to={"USD": "1"})
    early, _ = receive("S-18")
    late, _ = receive("S-01")
    problems = lambda n: {c["code"] for c in get(service, n).checks if not c["ok"]}
    assert problems(early) == {"large_amount"} and problems(late) == {"large_amount", "order_quantity", "order_total"}
    service.approve(people["manager"], late, NOTE)
    with pytest.raises(Refused, match="Say in the note"):  # the order is used up now, although this one came first
        service.approve(people["manager"], early)


# Accounts


def test_an_item_without_history_waits_for_an_account_and_is_known_afterwards(service, people, receive):
    number, status = receive("S-19")
    invoice = get(service, number)
    place = next(i for i, x in enumerate(invoice.coding) if x["account"] is None)
    assert status == "needs_review" and [c["code"] for c in invoice.checks if not c["ok"]] == ["account_missing"]
    with pytest.raises(Refused, match="needs an account"):
        service.approve(people["manager"], number, NOTE)
    for wrong in ("", "0000", "5080; DROP"):
        with pytest.raises(Refused, match="no such account"):
            service.correct(people["reviewer"], number, f"lines.{place}.account", wrong)
    with pytest.raises(Refused, match="no such line"):
        service.correct(people["reviewer"], number, "lines.99.account", "5200")
    service.correct(people["reviewer"], number, f"lines.{place}.account", "5200")
    service.approve(people["reviewer"], number)  # choosing an account does not call for a second person
    with service.sessions() as session:
        learned = session.scalars(select(Booked).where(Booked.vendor_id == "V08", Booked.description == "On-site measuring visit")).one()
    assert (learned.account, learned.uses) == ("5200", 1)

    # The next one gets a guess, which still waits for a person. After that the account is known.
    for expected in ("account_unsure", None):
        with service.sessions.begin() as session:
            session.get(Invoice, number).status = "rejected"
            session.connection().exec_driver_sql("DELETE FROM accepted")
        number, status = receive("S-19", b"\n" * (1 if expected else 2))
        assert get(service, number).coding[place]["account"] == "5200"
        if expected:
            assert status == "needs_review" and [c["code"] for c in get(service, number).checks if not c["ok"]] == [expected]
            service.approve(people["reviewer"], number)
        else:
            assert status == "ready"


def test_what_passed_alone_teaches_nothing(service, receive):
    with service.sessions() as session:
        before = {(b.item, b.account): b.uses for b in session.scalars(select(Booked))}
    assert receive("S-01")[1] == "ready"
    with service.sessions() as session:
        assert {(b.item, b.account): b.uses for b in session.scalars(select(Booked))} == before


def test_a_chosen_account_stays_with_its_line(service, people, receive):
    number, _ = receive("S-19")
    ravi = people["reviewer"]
    service.correct(ravi, number, "lines.2.account", "6400")
    service.change_rows(ravi, number, "lines", 0)
    assert get(service, number).coding[1]["account"] == "6400" and get(service, number).coding[1]["by"] == ravi.email
    assert len(get(service, number).coding) == len(get(service, number).extraction["lines"])


# Figures


def test_the_figures_count_what_happened(service, people, receive):
    with service.sessions() as session:
        assert figures.collect(session)["checked"] == 0
    receive("S-01")
    receive("S-01")
    wrong, _ = receive("S-05")
    receive("S-07")
    service.correct(people["reviewer"], wrong, "total", "389.92")
    service.approve(people["manager"], wrong)
    with service.sessions() as session:
        found = figures.collect(session)
    assert (found["checked"], found["passed"], found["approved"], found["waiting"], found["duplicates"]) == (4, 1, 1, 1, 1)
    # The wrong sum was repaired later. It still was a reason to stop.
    assert {r["code"] for r in found["reasons"]} == {"total", "bank_account", "duplicate"}
    assert all(r["text"] != r["code"] for r in found["reasons"])
    assert found["lines"] == found["lines_sure"] > 0 and found["lines_chosen"] == 0


def test_every_check_has_a_reason_in_words():
    """A check that is added later must not show up as a code."""
    import re
    from pathlib import Path

    source = (Path(figures.__file__).parent / "checks.py").read_text() + (Path(figures.__file__).parent / "orders.py").read_text()
    codes = set(re.findall(r'(?:Check|Problem)\(\s*"([a-z_]+)"', source))
    assert len(codes) > 35 and codes - set(figures.REASONS) <= {"account"}


def test_the_list_names_the_problem_and_a_changed_account_is_shown_next_to_the_known_one(service, people, receive):
    from invoicepipe.db import Invoice
    from invoicepipe.figures import REASONS
    from invoicepipe.service import summary

    with service.sessions() as session:
        changed = session.get(Invoice, receive("S-07")[0])
        fine = session.get(Invoice, receive("S-01")[0])
        issue = summary(changed, [])["issue"]
        assert (issue["code"], issue["title"]) == ("bank_account", REASONS["bank_account"]) and issue["detail"].startswith("On this invoice: ")
        assert summary(session.get(Invoice, receive("S-05")[0]), [])["issue"]["detail"] == "389.92 by the parts, 383.92 is stated."
        assert summary(fine, [])["issue"] is None
        check = next(c for c in changed.checks if c["code"] == "bank_account")
        here, known = check["compare"]
        number = changed.extraction["fields"]["bank_account"]["value"]
        assert here[1] == f"{number[:4]} … {number[-4:]}" and number not in str(check)
        assert known[1].startswith("ends in ") and known[1][-4:] != number[-4:]


def test_the_log_is_told_in_words():
    from invoicepipe.figures import told

    for action, detail, words in (
        ("uploaded", {"file": "a.pdf", "bytes": 36538}, "a.pdf, 37 KB"),
        ("checked", {"result": "high_risk", "extractor": "offline rules", "failed": ["bank_account", "total"]}, "The bank account has changed. The parts do not add up to the total. Values from offline rules."),
        ("checked", {"result": "ready", "extractor": "x", "failed": [], "input_tokens": 5200, "output_tokens": 310}, "Values from x. 5,200 tokens read and 310 written."),
        ("checked", {"result": "duplicate", "failed": ["duplicate"]}, "Received before."),
        ("split", {"into": ["R-0002", "R-0003"]}, "Into R-0002, R-0003"),
        ("corrected", {"field": "lines.1.unit_price", "old": "1.00", "new": "2.00"}, "Line 2 unit price, from 1.00 to 2.00"),
        ("corrected", {"field": "due_date", "old": None, "new": "2026-12-01"}, "Due, from nothing to 2026-12-01"),
        ("approved", {"note": "Called them", "despite": ["bank_account"]}, '"Called them" Although: The bank account has changed.'),
        ("approved", {"note": "", "despite": []}, ""),
        ("exported", {"target": "ledger", "bill": "BILL-1"}, "To the ledger, as BILL-1"),
        ("exported", {"target": "csv", "invoices": ["R-0001"]}, "To a CSV file: R-0001"),
        ("failed", {"reason": "It is locked."}, "It is locked."),
    ):
        assert told(action, detail) == words
