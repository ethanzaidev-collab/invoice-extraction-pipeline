"""The QuickBooks adapter against Intuit's published schema and a stand-in for the service.

Nothing here talks to QuickBooks. The field names and types come from Intuit's own schema file,
taken over by tools/quickbooks_schema.py; the behaviour of the stand-in follows Intuit's
description of request ids and faults.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from conftest import from_truth, load

from invoicepipe.export import LedgerError
from invoicepipe.quickbooks import QuickBooksLedger, QuickBooksSetup, to_quickbooks

SCHEMA = json.loads((Path(__file__).parent / "contract" / "quickbooks_types.json").read_text())
ACCOUNTS = {"shipping": "81", "tax": "82", "discount": "83", **{a["number"]: str(int(a["number"]) + 100) for a in load("accounts.json")}}
SETUP = QuickBooksSetup("1234567890", "sandbox", {f"V{i:02d}": str(200 + i) for i in range(1, 15)}, ACCOUNTS)


def record(truth: dict) -> dict:
    """An export record, as invoicepipe.export.record makes it."""
    ext = from_truth(truth)
    lines = [{**{k: x.value for k, x in line.items()}, "account": known["account"]["value"]} for line, known in zip(ext.lines, truth["lines"], strict=True)]
    return {"reference": "R-0001", "vendor_id": truth["vendor_id"], "document_type": ext.doc_type, **{k: x.value for k, x in ext.fields.items()},
            "lines": lines,
            "taxes": [{k: x.value for k, x in tax.items()} for tax in ext.taxes]}


def fields_of(name: str) -> dict:
    out = {}
    while name:
        out |= SCHEMA["types"][name]["fields"]
        name = SCHEMA["types"][name]["extends"]
    return out


def conforms(value, kind: str, many: bool, path: str) -> None:
    if many:
        assert isinstance(value, list), path
        for i, item in enumerate(value):
            conforms(item, kind, False, f"{path}[{i}]")
    elif kind in SCHEMA["types"]:
        assert isinstance(value, dict), path
        allowed = fields_of(kind)
        for key, item in value.items():
            assert key in allowed, f"{path}.{key} is not in Intuit's schema"
            conforms(item, allowed[key]["type"], allowed[key]["many"], f"{path}.{key}")
    elif kind in SCHEMA["enums"]:
        assert value in SCHEMA["enums"][kind], path
    elif kind == "ReferenceType":
        assert set(value) <= {"value", "name", "type"} and isinstance(value["value"], str) and value["value"], path
    elif kind == "decimal":
        assert type(value) in (int, float) and round(value, 2) == value, path
    elif kind == "date":
        assert date.fromisoformat(value), path
    elif kind == "string":
        assert isinstance(value, str) and value, path
    else:
        raise AssertionError(f"{path}: the test does not know the type {kind}")


class StandIn:
    """Keeps what it is sent; answers a repeated request id with the first answer."""

    def __init__(self):
        self.answers: dict[str, dict] = {}
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        entity = {"bill": "Bill", "vendorcredit": "VendorCredit"}[request.url.path.rsplit("/", 1)[1]]
        body, key = json.loads(request.content), request.url.params["requestid"]
        conforms(body, entity, False, entity)
        if key not in self.answers:
            total = float(sum(Decimal(str(x["Amount"])) for x in body["Line"]))
            self.answers[key] = {entity: {**body, "Id": str(len(self.answers) + 146), "SyncToken": "0", "TotalAmt": total}, "time": "2026-12-22T10:00:00.000-08:00"}
        return httpx.Response(200, json=self.answers[key])


def connected(handler) -> QuickBooksLedger:
    return QuickBooksLedger(SETUP, "token-that-is-secret", httpx.Client(base_url="https://qb.example", transport=httpx.MockTransport(handler)))


@pytest.fixture(scope="module")
def clean():
    return [t for t in load("truth/dev.json") if t["expected"]["route"] == "auto"]


def test_every_correct_invoice_becomes_a_valid_bill_with_the_same_total(clean):
    kinds = set()
    for truth in clean:
        bill = record(truth)
        entity, body = to_quickbooks(bill, SETUP)
        conforms(body, entity, False, entity)
        kinds.add(entity)
        total = sum(Decimal(str(x["Amount"])) for x in body["Line"])
        assert total == abs(Decimal(bill["total"])), truth["id"]
        assert body["VendorRef"]["value"] == SETUP.vendors[truth["vendor_id"]] and len(body["DocNumber"]) <= 21
        assert ("DueDate" in body) == (entity == "Bill" and bill["due_date"] is not None)
        if entity == "VendorCredit":
            assert all(x["Amount"] > 0 for x in body["Line"] if x["Description"] != "Discount")
    assert kinds == {"Bill", "VendorCredit"}


def test_a_request_has_the_documented_form(clean):
    service = StandIn()
    assert connected(service).send(record(clean[0]), "invoicepipe-R-0001-abc") == "Bill 146"
    request = service.requests[0]
    assert request.method == "POST" and request.url.path == "/v3/company/1234567890/bill"
    assert dict(request.url.params) == {"minorversion": "75", "requestid": "invoicepipe-R-0001-abc"}
    assert request.headers["authorization"] == "Bearer token-that-is-secret" and request.headers["accept"] == "application/json"


def test_a_repeated_export_is_the_same_bill(clean):
    service = StandIn()
    ledger = connected(service)
    assert ledger.send(record(clean[0]), "k1") == ledger.send(record(clean[0]), "k1")
    assert len(service.answers) == 1


ERROR = {"Message": "Duplicate Document Number Error", "Detail": "Duplicate Document Number Error : You must specify a different number.", "code": "6140", "element": ""}
FAULT = {"Fault": {"Error": [ERROR], "type": "ValidationFault"}, "time": "2026-12-22T10:00:00.000-08:00"}


@pytest.mark.parametrize(("answer", "says"), [
    (httpx.Response(400, json=FAULT), "different number. (code 6140)"),
    (httpx.Response(200, json=FAULT), "different number. (code 6140)"),
    (httpx.Response(401, json={}), "sign-in has expired"), (httpx.Response(429, json={}), "busy"), (httpx.Response(503, text="x"), "busy"),
    (httpx.Response(200, text="<html>"), "cannot be read"), (httpx.Response(200, json={}), "did not confirm"), (httpx.Response(200, json=[]), "did not confirm"),
    (httpx.Response(403, json={"fault": {"error": [{"message": "ApplicationAuthorizationFailed"}]}}), "ApplicationAuthorizationFailed"),
    (httpx.Response(200, json={"Bill": {"Id": "9", "TotalAmt": 1.0}}), "with a total of 1.0"),
    (httpx.Response(200, json={"Bill": {"Id": "9"}}), "with a total of None"),
])
def test_faults_become_sentences(answer, says, clean):
    with pytest.raises(LedgerError) as caught:
        connected(lambda _: answer).send(record(clean[0]), "k")
    assert says in str(caught.value) and "secret" not in str(caught.value)


def test_a_lost_connection_can_be_repeated(clean):
    def lost(request):
        raise httpx.ReadTimeout("gone", request=request)

    with pytest.raises(LedgerError, match="nothing is booked twice"):
        connected(lost).send(record(clean[0]), "k")


def test_what_quickbooks_cannot_take_is_refused_before_it_is_sent(clean):
    service = StandIn()
    bill = record(clean[0])
    for change, says in (({"invoice_number": "X" * 22}, "up to 21"), ({"vendor_id": "V99"}, "no QuickBooks vendor"), ({"total": "1.00"}, "do not add up"), ({"vendor_id": None}, "no QuickBooks vendor")):
        with pytest.raises(LedgerError, match=says):
            connected(service).send({**bill, **change}, "k")
    with pytest.raises(LedgerError, match="too long"):
        connected(service).send(bill, "k" * 51)
    assert service.requests == []


def test_a_line_accepted_without_quantity_or_description_is_still_booked(clean):
    bill = record(clean[0])
    bill["lines"][0].update(quantity=None, unit_price=None, description=None)
    entity, body = to_quickbooks(bill, SETUP)
    conforms(body, entity, False, entity)
    assert body["Line"][0]["Description"] == "No description"


def test_each_line_goes_to_its_own_account(clean):
    truth = next(t for t in clean if len({x["account"]["value"] for x in t["lines"]}) > 1)
    _, body = to_quickbooks(record(truth), SETUP)
    booked = [x["AccountBasedExpenseLineDetail"]["AccountRef"]["value"] for x in body["Line"]]
    assert booked[: len(truth["lines"])] == [SETUP.accounts[x["account"]["value"]] for x in truth["lines"]]
    bill = record(truth)
    for account in (None, "9999"):
        bill["lines"][0]["account"] = account
        with pytest.raises(LedgerError, match="no QuickBooks account"):
            to_quickbooks(bill, SETUP)


def test_the_example_setup_can_be_loaded_and_bad_ones_are_explained(tmp_path):
    example = Path(__file__).parent.parent / "quickbooks.example.json"
    assert QuickBooksSetup.load(example).environment == "sandbox"
    good = json.loads(example.read_text())
    for change in ({"company": "../x"}, {"environment": "live"}, {"accounts": {"tax": "1"}}, {"vendors": None}):
        path = tmp_path / "x.json"
        path.write_text(json.dumps({**good, **change}))
        with pytest.raises(SystemExit):
            QuickBooksSetup.load(path)


def test_exporting_through_the_service(service, people, receive):
    from invoicepipe.export import send_to_ledger

    receive("S-01")
    receive("S-10")
    stand_in = StandIn()
    ledger = connected(stand_in)
    assert send_to_ledger(service, people["manager"], ledger)["sent"] == ["R-0001", "R-0002"]
    assert send_to_ledger(service, people["manager"], ledger)["sent"] == []
    assert [r.url.path.rsplit("/", 1)[1] for r in stand_in.requests] == ["bill", "vendorcredit"]


def test_tax_without_a_rate_is_a_line_of_its_own(clean):
    from invoicepipe.quickbooks import to_quickbooks

    bill = next(record(t) for t in clean if len(t["taxes"]) == 1 and t["doc_type"] == "invoice")
    _, with_rate = to_quickbooks(bill, SETUP)
    _, without = to_quickbooks({**bill, "taxes": [], "tax_total": bill["taxes"][0]["amount"]}, SETUP)  # as export.record gives it
    assert [x["Amount"] for x in without["Line"]] == [x["Amount"] for x in with_rate["Line"]]
    assert without["Line"][-1]["Description"] == "Tax"


@pytest.mark.parametrize(("change", "only_this"), [({"invoice_number": "X" * 22}, True), ({"vendor_id": "V99"}, True), ({"total": "1.00"}, True)])
def test_a_fault_of_one_bill_is_told_apart_from_a_ledger_that_is_down(change, only_this, clean):
    with pytest.raises(LedgerError) as caught:
        connected(StandIn()).send({**record(clean[0]), **change}, "k")
    assert caught.value.only_this is only_this


@pytest.mark.parametrize(("answer", "only_this"), [
    (httpx.Response(401), False), (httpx.Response(429), False), (httpx.Response(503), False), (httpx.Response(200, text="<html>"), False),
    (httpx.Response(403, json={"fault": {"error": [{"message": "ApplicationAuthorizationFailed"}]}}), False),
    (httpx.Response(400, json={"Fault": {"Error": [{"Message": "Duplicate Document Number Error"}]}}), True),
    (httpx.Response(200, json={"Bill": {"Id": "9", "TotalAmt": 1.0}}), True),
])
def test_only_an_answer_about_this_bill_lets_the_next_one_through(answer, only_this, clean):
    with pytest.raises(LedgerError) as caught:
        connected(lambda _: answer).send(record(clean[0]), "k")
    assert caught.value.only_this is only_this
