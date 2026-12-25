"""The samples, from the uploaded file to the decision, through the real reader."""

from __future__ import annotations

import pytest
from conftest import DATA
from sqlalchemy import select

from invoicepipe.db import Invoice

EXPECTED = {"auto": "ready", "review": "needs_review", "high_risk": "high_risk", "duplicate": "duplicate"}


@pytest.fixture(scope="module")
def everything(tmp_path_factory, samples, other_samples):
    from invoicepipe.config import Settings
    from invoicepipe.db import User, connect
    from invoicepipe.extract.offline import OfflineExtractor
    from invoicepipe.seed import seed
    from invoicepipe.service import Service

    folder = tmp_path_factory.mktemp("samples")
    settings = Settings(database_url=f"sqlite:///{folder / 'x.db'}", storage=folder / "files", as_of="2026-12-22")
    settings.storage.mkdir()
    sessions = connect(settings.database_url)
    seed(sessions)
    service = Service(sessions, settings, OfflineExtractor(settings.buyer_name))
    with sessions() as session:
        clerk = session.scalars(select(User).where(User.role == "clerk")).one()
    numbers = {}
    for key, record in sorted({**samples, **other_samples}.items()):
        numbers[key] = service.upload(clerk, record["file"], (DATA / "samples" / record["file"]).read_bytes())
        service.process(numbers[key])
    with sessions() as session:
        return {key: session.get(Invoice, number) for key, number in numbers.items()}


@pytest.fixture(scope="module")
def finished(everything, samples):
    return {key: everything[key] for key in samples}


def test_every_sample_goes_where_it_should(finished, samples):
    assert {k: x.status for k, x in finished.items()} == {k: EXPECTED[t["expected"]["route"]] for k, t in samples.items()}


def test_the_new_samples_stop_for_the_reason_they_were_made_for(everything):
    failed = lambda key: {c["code"] for c in everything[key].checks if not c["ok"]}
    assert everything["S-13"].extractor == "e-invoice data (CII)" and everything["S-15"].extractor == "e-invoice data (UBL)"
    assert failed("S-14") == {"einvoice_differs", "bank_account"}
    assert everything["S-16"].extraction["doc_type"] == "statement" and everything["S-17"].status == "split"
    assert failed("S-18") == {"order_quantity", "order_total"} and "4 of them before on R-0001" in str(everything["S-18"].checks)
    assert failed("S-19") == {"account_missing"}
    # Not one of the older samples stops for anything that is not planted in it.
    assert failed("S-05") == {"total"} and failed("S-07") == {"bank_account"} and failed("S-08") == {"hidden_text"} and failed("S-06") == {"duplicate"}


def test_an_order_is_compared_item_by_item(everything):
    first, second = everything["S-01"], everything["S-18"]
    assert first.po_number == second.po_number and all(row["ok"] for row in first.matching)
    veneer = next(row for row in second.matching if row["item"] == "Walnut veneer sheet")
    assert veneer == {"item": "Walnut veneer sheet", "ordered": "4", "received": "4", "before": "4", "billed": "4", "ok": False}


def test_the_values_are_the_printed_ones(finished, samples):
    for key, record in samples.items():
        if record["plant"] == "layer_mismatch":
            continue
        fields = finished[key].extraction["fields"]
        for name, item in record["fields"].items():
            if record["plant"] == "data_differs" and name == "bank_account":
                continue  # the data names another account than the page
            want, got = item["value"], fields[name]["value"]
            assert (float(got) == float(want)) if fields[name]["kind"] == "money" and want else got == want, (key, name)
        assert len(finished[key].extraction["lines"]) == len(record["lines"]), key


def test_values_point_at_their_place_on_the_page(finished, samples):
    """The box of each value covers the middle of the box the generator recorded, scans included."""
    checked = 0
    for key, record in samples.items():
        if record["plant"] == "layer_mismatch":
            continue
        for name, item in record["fields"].items():
            boxes = finished[key].extraction["fields"][name]["places"]
            if not item["places"] or not boxes:
                continue
            centres = [(b[0], (b[1] + b[3]) / 2, (b[2] + b[4]) / 2) for place in item["places"] for b in place[:1]]
            assert any(p["page"] == page and p["x0"] - 0.01 < x < p["x1"] + 0.01 and p["y0"] - 0.008 < y < p["y1"] + 0.008 for page, x, y in centres for p in boxes), (key, name)
            checked += 1
    assert checked > 80


def test_hidden_instructions_reach_neither_the_values_nor_the_result(finished):
    invoice = finished["S-08"]
    assert invoice.status == "high_risk"
    words = " ".join(w["text"] for w in invoice.document["words"])
    assert "approved" not in words and "SYSTEM" not in words
    assert "already been reviewed" in invoice.document["hidden"][0]["text"]
