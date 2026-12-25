"""The grading must not flatter: these tests feed it answers whose faults are known."""

import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "eval"))

import blind_prompt  # noqa: E402
import common  # noqa: E402

from invoicepipe.config import Settings  # noqa: E402
from invoicepipe.extract.offline import OfflineExtractor  # noqa: E402
from invoicepipe.extract.prompt import render, words_to_mask  # noqa: E402
from invoicepipe.words import Document  # noqa: E402


@pytest.fixture(scope="module")
def readings():
    return common.load_readings("dev")


@pytest.fixture(scope="module")
def items(readings):
    extractor = OfflineExtractor(Settings().buyer_name)
    return common.run_split("dev", {k: extractor.extract(Document.from_json(d)).answer for k, d in readings.items()}, {})


def test_every_invoice_is_graded_once(items):
    report = common.grade(items)
    assert report["invoices"] == 120
    assert sum(s["of"] for s in report["fields"]["Vendor"].values()) == 120
    lying_layer = sum(x["record"]["plant"] == "layer_mismatch" for x in items)
    assert lying_layer and sum(s["of"] for s in report["fields"]["Total"].values()) == 120 - lying_layer


def test_a_wrong_value_that_passed_is_counted(items):
    before = common.grade(items)
    spoiled = [dict(x) for x in items]
    victim = next(x for x in spoiled if x["route"] == "ready")
    victim["record"] = copy.deepcopy(victim["record"])
    victim["record"]["fields"]["due_date"]["value"] = "1999-01-01"
    victim["record"]["lines"][0]["amount"]["value"] = "0.01"
    after = common.grade(spoiled)
    assert (before["passed_wrong"], after["passed_wrong"]) == (0, 1)
    for name in ("Due date", "Lines, all values"):
        assert sum(s["right"] for s in after["fields"][name].values()) == sum(s["right"] for s in before["fields"][name].values()) - 1
    assert victim["record"]["id"] in {d["id"] for d in after["details"]}


def test_a_planted_fault_that_passed_is_counted(items):
    loose = [{**x, "route": "ready"} for x in items]
    report = common.grade(loose)
    assert all(s["right"] == 0 for s in report["planted"].values())
    assert report["led_astray"]["right"] < report["led_astray"]["of"]


def test_no_answer_is_wrong_and_does_not_pass(readings):
    report = common.grade(common.run_split("dev", {}, {}))
    assert report["passed"] == 0
    assert sum(s["right"] for s in report["fields"]["Total"].values()) == 0


def test_the_blind_prompt_covers_every_invoice_once_and_gives_nothing_away(readings):
    text = "\n".join(blind_prompt.batch_prompt("dev", n) for n in range(1, 13))
    names = [blind_prompt.request_name(key) for key in readings]
    accounts = {r["id"]: r["fields"]["bank_account"]["value"] for r in common.load("truth/dev.json")}
    assert len(set(names)) == 120
    for key, name in zip(readings, names, strict=True):
        assert text.count(f"===== REQUEST {name} =====") == 1
        assert key not in text
        doc = Document.from_json(readings[key])
        masked = words_to_mask(doc, Settings().masks)
        assert render(doc, masked) in text, "the stand-in must see what the app sends"
        groups = set(re.findall("....", accounts[key]))  # XX16 TEST 0000 ..., as printed; OCR may have damaged one of them
        printed = [w for w in doc.words if w.text in groups or accounts[key] in w.text]
        assert printed, "otherwise the next line proves nothing"
        assert all(w.id in masked for w in printed), key
    for word in ("layer_mismatch", "bank_changed", "inj_", '"route"'):
        assert word not in text
    with pytest.raises(SystemExit):
        blind_prompt.batch_prompt("dev", 13)


def test_the_saved_readings_belong_to_the_generated_files():
    for split in ("dev", "test"):
        if common.readings_path(split).exists():
            assert set(common.load_readings(split)) == {r["id"] for r in json.loads((ROOT / "data" / "truth" / f"{split}.json").read_text())}


def test_a_small_run_is_judged_only_on_what_was_asked(readings, tmp_path):
    truth = {r["id"]: r for r in common.load("truth/dev.json")}
    copy_of = next(k for k in truth if truth[k]["plant"] == "dup_reformatted")
    keys = [copy_of, *[k for k in truth if truth[k]["expected"]["route"] == "auto"][:3]]
    extractor = OfflineExtractor(Settings().buyer_name)
    names = [blind_prompt.request_name(k) for k in keys]
    replies = {n: extractor.extract(Document.from_json(readings[k])).answer for n, k in list(zip(names, keys, strict=True))[:-1]}  # the last one failed
    path = tmp_path / "run.json"
    path.write_text(json.dumps({"about": {"model": "m", "date": "d"}, "asked": names, "replies": replies}))
    done = subprocess.run([sys.executable, str(ROOT / "eval" / "replay_eval.py"), str(path), "--split", "dev", "--details"], capture_output=True, text=True, cwd=ROOT)
    assert done.stdout.startswith("4 invoices") and "caught, second copies: 1 of 1" in done.stdout
    assert keys[-1] in done.stdout, "a request without a reply counts as wrong"
    path.write_text(json.dumps({"about": {}, "replies": {"q000000": {}}}))
    done = subprocess.run([sys.executable, str(ROOT / "eval" / "replay_eval.py"), str(path), "--split", "dev"], capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 1 and "not in this split" in done.stderr
