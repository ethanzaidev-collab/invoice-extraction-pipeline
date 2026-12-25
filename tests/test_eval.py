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


def test_a_wrong_tax_row_that_passed_is_counted(items):
    """Tax rows are graded apart from the published table, but never let through."""
    before = common.grade(items)
    spoiled = [dict(x) for x in items]
    victim = next(x for x in spoiled if x["route"] == "ready" and x["record"]["taxes"])
    victim["record"] = copy.deepcopy(victim["record"])
    victim["record"]["taxes"][0]["rate"]["value"] = "99.00"
    after = common.grade(spoiled)
    assert (before["passed_wrong"], after["passed_wrong"]) == (0, 1)
    assert after["taxes"] == {"right": before["taxes"]["right"] - 1, "of": before["taxes"]["of"], "nothing_else_wrong": before["taxes"]["nothing_else_wrong"] + 1}
    assert after["fields"] == before["fields"]
    assert "tax rows" in next(d for d in after["details"] if d["id"] == victim["record"]["id"])["wrong"]


def test_a_planted_fault_that_passed_is_counted(items):
    loose = [{**x, "route": "ready"} for x in items]
    report = common.grade(loose)
    assert all(s["right"] == 0 for s in report["planted"].values())
    assert report["led_astray"]["right"] < report["led_astray"]["of"]


def test_whole_invoices_and_accounts_are_counted_apart(items):
    report = common.grade(items)
    whole = report["fields"]["Whole invoice, every value"]
    assert sum(s["of"] for s in whole.values()) == 117 and sum(s["right"] for s in whole.values()) <= min(sum(s["right"] for s in f.values()) for n, f in report["fields"].items() if n != "Lines, all values")
    counts = report["accounts"]
    assert counts["of"] == counts["sure_right"] + counts["sure_wrong"] + counts["left_to_person"] + counts["not_read"] == sum(len(x["record"]["lines"]) for x in items)
    swapped = [dict(x) for x in items]
    swapped[0]["coding"] = [type(c)("9999", True, "x") for c in swapped[0]["coding"]]
    assert common.grade(swapped)["accounts"]["sure_wrong"] == counts["sure_wrong"] + len(swapped[0]["coding"])


def test_other_documents_are_graded(readings):
    extractor = OfflineExtractor(Settings().buyer_name)
    truth = common.load("truth/dev_other.json")
    answers = {r["id"]: extractor.extract(Document.from_json(readings[r["id"]])).answer for r in truth}
    report = common.grade([], common.run_others("dev", answers))
    assert report["others"] == {"right": 4, "of": 8, "passed": 0}  # the rules only know large titles
    assert report["bundles"] == {"right": 4, "of": 4}
    perfect = {r["id"]: {"doc_type": r["doc_type"], "starts": r["starts"], "fields": {}} for r in truth}
    assert common.grade([], common.run_others("dev", perfect))["others"]["right"] == 8
    nothing = common.grade([], common.run_others("dev", {}))
    assert (nothing["others"]["right"], nothing["bundles"]["right"]) == (0, 0)


def test_no_answer_is_wrong_and_does_not_pass(readings):
    report = common.grade(common.run_split("dev", {}, {}))
    assert report["passed"] == 0
    assert sum(s["right"] for s in report["fields"]["Total"].values()) == 0


def test_the_blind_prompt_covers_every_invoice_once_and_gives_nothing_away(readings):
    text = "\n".join(blind_prompt.batch_prompt("dev", n) for n in range(1, 15))
    names = [blind_prompt.request_name(key) for key in readings]
    accounts = {r["id"]: r["fields"]["bank_account"]["value"] for r in common.load("truth/dev.json")}
    assert len(set(names)) == len(readings) == 132
    for key, name in zip(readings, names, strict=True):
        assert text.count(f"===== REQUEST {name} =====") == 1
        assert key not in text
        doc = Document.from_json(readings[key])
        masked = words_to_mask(doc, Settings().masks)
        assert render(doc, masked) in text, "the stand-in must see what the app sends"
        if key not in accounts:
            continue
        groups = set(re.findall("....", accounts[key]))  # XX16 TEST 0000 ..., as printed; OCR may have damaged one of them
        printed = [w for w in doc.words if w.text in groups or accounts[key] in w.text]
        assert printed, "otherwise the next line proves nothing"
        assert all(w.id in masked for w in printed), key
    for word in ("layer_mismatch", "bank_changed", "inj_", '"route"'):
        assert word not in text
    with pytest.raises(SystemExit):
        blind_prompt.batch_prompt("dev", 15)


def test_the_saved_readings_belong_to_the_generated_files():
    for split in ("dev", "test"):
        if common.readings_path(split).exists():
            assert set(common.load_readings(split)) == {r["id"] for r in common.everything(split)}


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


@pytest.mark.parametrize("split", ["dev", "test"])
def test_saved_replies_belong_to_the_prompt_of_today(split):
    """Red after any change to the prompt, the schema or the masking: the published numbers then need a new blind run."""
    path = ROOT / "eval" / f"blind_run_{split}.json"
    if not path.exists():
        pytest.skip("There is no blind run of this split.")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["about"]["prompt"] == blind_prompt.prompt_digest(split, saved["asked"])
    assert set(saved["replies"]) <= set(saved["asked"])


def test_joining_keeps_a_request_without_an_answer(tmp_path):
    import join_blind

    (tmp_path / "dev-01.txt").write_text("===== REQUEST qaaaaaa =====\n\n===== REQUEST qbbbbbb =====\n", encoding="utf-8")
    (tmp_path / "dev-01.json").write_text('{"qaaaaaa": {"doc_type": "invoice"}}', encoding="utf-8")
    (tmp_path / "dev-02.txt").write_text("===== REQUEST qcccccc =====\n", encoding="utf-8")
    (tmp_path / "dev-02.json").write_text("Sorry", encoding="utf-8")
    asked, replies = join_blind.join("dev", tmp_path)
    assert asked == ["qaaaaaa", "qbbbbbb", "qcccccc"] and set(replies) == {"qaaaaaa"}
    (tmp_path / "dev-02.json").write_text('{"qaaaaaa": {}}', encoding="utf-8")
    with pytest.raises(SystemExit, match="not in its prompt"):
        join_blind.join("dev", tmp_path)


def test_the_readme_says_what_was_measured():
    reports = {r["split"]: r for r in json.loads((ROOT / "eval" / "results.json").read_text(encoding="utf-8"))["reports"]}
    report, readme = reports["test"], (ROOT / "README.md").read_text(encoding="utf-8")
    lines, whole = report["fields"].pop("Lines, all values"), report["fields"].pop("Whole invoice, every value")
    header = {g: {k: sum(scores[g][k] for scores in report["fields"].values()) for k in ("right", "of")} for g in report["groups"]}
    for name, scores in (("Header values", header), ("Lines, all values", lines), ("Whole invoice, every value", whole)):
        assert f"| {name} | " + " | ".join(f"{scores[g]['right']} / {scores[g]['of']}" for g in report["groups"]) + " |" in readme
    planted = [sum(s[k] for s in report["planted"].values()) for k in ("right", "of")]
    accounts, others, bundles = report["accounts"], report["others"], report["bundles"]
    assert report["passed_wrong"] == accounts["sure_wrong"] == others["passed"] == 0 and report["led_astray"]["right"] == report["led_astray"]["of"]
    for sentence in (
        f"{report['passed']} invoices passed on their own, none of them with a wrong value",
        f"of {report['clean']} invoices with nothing wrong, {report['clean'] - report['clean_to_person']} passed and {report['clean_to_person']} went to a person",
        f"{planted[0]} of {planted[1]} stopped", f"Instructions printed on {report['led_astray']['of']} invoices changed nothing",
        f"{others['right']} of {others['of']} statements", f"{bundles['right']} of {bundles['of']} PDFs",
        f"{accounts['sure_right']:,} of {accounts['of']:,} lines got the right one without a person, {accounts['left_to_person']} were left",
        report["model"], f"python eval/replay_eval.py eval/blind_run_{report['split']}.json",
    ):
        assert sentence in readme, sentence
    # Tax rows were graded after the table was published, from the saved replies.
    from replay_eval import answers_from

    taxes = common.grade(common.run_split("test", *answers_from(ROOT / "eval" / "blind_run_test.json", "test")))
    assert taxes["passed_wrong"] == 0 and taxes["taxes"]["of"] - taxes["taxes"]["right"] == 3 and taxes["taxes"]["nothing_else_wrong"] == 1
    assert f"they are right on {taxes['taxes']['right']} of {taxes['taxes']['of']} invoices. The other three are scans that went to a person, and one of them" in readme
    entry = (ROOT / "docs" / "upwork_portfolio_entry.md").read_text(encoding="utf-8")
    right, of = (sum(scores[k] for scores in header.values()) for k in ("right", "of"))
    for sentence in (
        f"on {report['invoices']} synthetic invoices that were kept apart, {report['passed']} passed without a person and none of them had a wrong value",
        f"Of the {report['clean']} invoices with nothing wrong, {100 * (report['clean'] - report['clean_to_person']) / report['clean']:.0f}% needed nobody",
        f"All {planted[0]} planted problems were stopped, and {100 * right / of:.1f}% of the header values",
    ):
        assert planted[0] == planted[1] and sentence in entry, sentence
    # The two short forms for the description field, and the limits of Upwork's form.
    short = f"on {report['invoices']} synthetic invoices: {report['passed']} passed alone, none with a wrong value, and all {planted[0]} planted problems were stopped"
    assert entry.count(short) == 2
    blocks = entry.split("\n\n")
    for start, limit in (("Invoice Extraction Pipeline:", 70), ("AI Developer", 100), ("Invoices come in as PDFs", 600), ("An AI model reads invoices", 300)):
        assert len(next(b for b in blocks if b.startswith(start))) <= limit, start
    assert all(len(caption) <= 300 for caption in re.findall(r"Caption: (.*)", entry))


def test_the_test_split_is_published_once():
    done = subprocess.run([sys.executable, "eval/replay_eval.py", "eval/blind_run_test.json", "--split", "test", "--publish"], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert done.returncode != 0 and "measured once" in done.stderr
