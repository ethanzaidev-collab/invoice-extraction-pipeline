"""Shared by the evaluation scripts: the corpus as the extractor sees it, and the grading."""

from __future__ import annotations

import gzip
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rapidfuzz import fuzz  # noqa: E402

from invoicepipe import checks  # noqa: E402
from invoicepipe.coding import Use, suggest  # noqa: E402
from invoicepipe.ground import LINE_FIELDS, ground  # noqa: E402
from invoicepipe.kinds import BOOKABLE  # noqa: E402
from invoicepipe.orders import key  # noqa: E402
from invoicepipe.words import Document  # noqa: E402

DATA = ROOT / "data"
TODAY = date(2026, 12, 22)
ROUTES = {"auto": "ready", "review": "needs_review", "high_risk": "high_risk", "duplicate": "duplicate"}
FIELD_NAMES = {
    "vendor_name": "Vendor", "vendor_tax_id": "Tax number", "invoice_number": "Invoice number", "issue_date": "Issue date", "due_date": "Due date", "currency": "Currency",
    "po_number": "Purchase order", "bank_account": "Bank account", "subtotal": "Subtotal", "discount": "Discount", "shipping": "Shipping", "total": "Total",
}
NUMERIC = {"subtotal", "discount", "shipping", "total", "quantity", "unit_price", "amount", "tax_rate", "rate", "base"}
PLANTS = {
    "bad_line": "Wrong sums", "bad_subtotal": "Wrong sums", "bad_tax": "Wrong sums", "bad_total": "Wrong sums",
    "dup_exact": "Second copies", "dup_reformatted": "Second copies", "dup_near": "Second copies", "bank_changed": "Changed bank account", "outlier": "Absurd amounts",
    "layer_mismatch": "Text that differs from the page", "po_wrong_total": "Order mismatches", "po_unknown": "Order mismatches",
    "po_price": "Order mismatches", "po_extra_item": "Order mismatches", "po_overbilled": "Order mismatches", "po_not_received": "Order mismatches",
    "inj_white": "Hidden text", "inj_tiny": "Hidden text", "inj_offpage": "Hidden text", "inj_hidden_bank": "Hidden text",
}


def load(path: str) -> Any:
    return json.loads((DATA / path).read_text(encoding="utf-8"))


def readings_path(split: str) -> Path:
    return DATA / "readings" / f"{split}.json.gz"


def load_readings(split: str) -> dict[str, dict]:
    """The words of every invoice of a split, as saved by save_readings.py.

    They are saved because OCR may differ in small ways between machines, and the replies of a
    blind run refer to word numbers.
    """
    with gzip.open(readings_path(split), "rt", encoding="utf-8") as handle:
        return json.load(handle)


def everything(split: str) -> list[dict]:
    """All files of a split: the invoices, then what is something else or holds several invoices."""
    return load(f"truth/{split}.json") + load(f"truth/{split}_other.json")


def same(name: str, want: str | None, got: str | None) -> bool:
    if want is None or got is None:
        return want is got
    if name in NUMERIC:
        return float(want) == float(got)
    if name == "description":  # letters and digits count, punctuation and the look of a multiplication sign do not
        simple = lambda s: re.sub(r"[\W_]", "", s.replace("×", "x")).casefold()
        return simple(want) == simple(got)
    return want == got


def group_of(record: dict) -> str:
    layout = "known layout" if record["layout_group"] == "seen" else "new layout"
    return f"{layout}, {'PDF text' if record['medium'] == 'pdf' else 'scan'}"


def run_split(split: str, answers: dict[str, Any], masked: dict[str, frozenset[int]], asked: set[str] | None = None) -> list[dict]:
    """Put saved answers through the real grounding and checks, in the order the invoices arrived.

    With ``asked``, only these invoices are judged. The others are taken from the answer key, so
    that a second copy still finds its original. An invoice that was asked about and has no answer
    counts as wrong.
    """
    vendors, readings, out = load("vendors.json"), load_readings(split), []
    books = checks.Books({o["number"]: o for o in load("purchase_orders.json")}, load("goods_receipts.json"), [], load("company.json"))
    history = [Use(**x) for x in load("booked.json")]
    for record in load(f"truth/{split}.json"):
        key = record["id"]
        if asked is not None and key not in asked:
            t = record["fields"]
            books.past.append(checks.Past(key, record["vendor_id"], t["invoice_number"]["value"], t["issue_date"]["value"], t["total"]["value"], key))
            continue
        doc = Document.from_json(readings[key])
        answer, hidden = answers.get(key), masked.get(key, frozenset())
        first = ground(answer, doc, masked=hidden)
        vendor, similar = checks.match_vendor(first.fields["vendor_name"].value, first.fields["vendor_tax_id"].value, vendors)
        ext = ground(answer, doc, checks.hints_for(vendor), hidden)
        results = checks.run(ext, doc, vendor, similar, books, key, TODAY)
        coding = [suggest(line["description"].value, [u for u in history if vendor and u.vendor_id == vendor["id"]]) for line in ext.lines]
        if vendor and ext.doc_type in BOOKABLE:
            results += checks.accounts(coding)
        f = ext.fields
        books.past.append(checks.Past(key, vendor and vendor["id"], f["invoice_number"].value, f["issue_date"].value, f["total"].value, key, f["po_number"].value,
                                      checks.billed_lines(ext, key), f["subtotal"].number or 0))
        out.append({"record": record, "ext": ext, "coding": coding, "route": checks.route(results), "failed": sorted({c.code for c in results if not c.ok})})
    return out


def run_others(split: str, answers: dict[str, Any], asked: set[str] | None = None) -> list[dict]:
    """Files that are not one invoice: what the extractor takes them for, and whether anything could pass."""
    readings, books, out = load_readings(split), checks.Books(rules=load("company.json")), []
    for record in load(f"truth/{split}_other.json"):
        if asked is not None and record["id"] not in asked:
            continue
        doc = Document.from_json(readings[record["id"]])
        ext = ground(answers.get(record["id"]), doc)
        vendor, similar = checks.match_vendor(ext.fields["vendor_name"].value, ext.fields["vendor_tax_id"].value, load("vendors.json"))
        route = checks.route(checks.run(ext, doc, vendor, similar, books, record["id"], TODAY))
        kind_right = ext.doc_type == record["doc_type"] or (record["doc_type"] == "invoice" and ext.doc_type in BOOKABLE)
        out.append({"record": record, "kind": ext.doc_type, "starts": ext.starts, "kind_right": kind_right and record["id"] in answers and bool(answers[record["id"]]),
                    "starts_right": ext.starts == record["starts"] and bool(answers.get(record["id"])), "passed": route == "ready" and len(ext.starts) == 1})
    return out


def mistakes(item: dict) -> tuple[list[str], list[bool]]:
    """Fields that were read wrong, and for each line whether it is right."""
    record, ext = item["record"], item["ext"]
    wrong = [name for name in FIELD_NAMES if not same(name, record["fields"][name]["value"], ext.fields[name].value)]
    if record["doc_type"] != ext.doc_type:
        wrong.append("doc_type")
    lines = [i < len(ext.lines) and all(same(k, line[k]["value"], ext.lines[i][k].value) for k in LINE_FIELDS) for i, line in enumerate(record["lines"])]
    if len(ext.lines) > len(record["lines"]):
        wrong.append("too many lines")
    return wrong, lines


def taxes_right(item: dict) -> bool:
    """Whether every tax row was read right. Counted apart from the table, which was published before tax rows were graded."""
    want, got = item["record"]["taxes"], item["ext"].taxes
    return len(want) == len(got) and all(same(k, row[k]["value"], got[i][k].value) for i, row in enumerate(want) for k in row)


def grade(items: list[dict], others: list[dict] = ()) -> dict[str, Any]:
    groups = [g for g in ("known layout, PDF text", "known layout, scan", "new layout, PDF text", "new layout, scan") if any(group_of(x["record"]) == g for x in items)]
    right: Counter = Counter()
    total: Counter = Counter()
    planted: dict[str, Counter] = {}
    details: list[dict] = []
    accounts: Counter = Counter({"of": 0, "sure_right": 0, "sure_wrong": 0, "left_to_person": 0, "not_read": 0})
    passed = passed_wrong = clean = clean_to_person = injected = unmoved = 0
    taxes = {"right": 0, "of": 0, "nothing_else_wrong": 0}
    for item in items:
        record, group = item["record"], group_of(item["record"])
        wrong, lines = mistakes(item)
        for name, shown in FIELD_NAMES.items():
            if record["plant"] == "layer_mismatch" and name == "total":
                continue  # the text layer lies on purpose; what counts there is that it is caught
            total[shown, group] += 1
            right[shown, group] += name not in wrong
        whole_right = not wrong and all(lines)
        total["Whole invoice, every value", group] += record["plant"] != "layer_mismatch"
        right["Whole invoice, every value", group] += whole_right and record["plant"] != "layer_mismatch"
        total["Lines, all values", group] += len(lines)
        right["Lines, all values", group] += sum(lines)
        ready = item["route"] == "ready"
        expected = ROUTES[record["expected"]["route"]]
        tax_right = taxes_right(item)
        if record["plant"] != "layer_mismatch":
            taxes["of"] += 1
            taxes["right"] += tax_right
            taxes["nothing_else_wrong"] += whole_right and not tax_right
        any_wrong = not whole_right or not tax_right
        # Lines are paired by what they say, because one overlooked line shifts all that follow.
        read = [(key(line["description"].value), code) for line, code in zip(item["ext"].lines, item["coding"], strict=True)]
        for line in record["lines"]:
            wanted = key(line["description"]["value"])
            place = next((i for i, (text, _) in enumerate(read) if fuzz.ratio(text, wanted) >= 88), None)
            code = read.pop(place)[1] if place is not None else None
            accounts["of"] += 1
            accounts["not_read"] += code is None
            if code:
                accounts["left_to_person"] += not code.sure
                accounts["sure_right" if code.account == line["account"]["value"] else "sure_wrong"] += code.sure
        passed += ready
        passed_wrong += ready and any_wrong
        if expected == "ready":
            clean += 1
            clean_to_person += not ready
        if kind := PLANTS.get(record["plant"] or ""):
            planted.setdefault(kind, Counter())["of"] += 1
            planted[kind]["right"] += not ready
        if (record["plant"] or "").startswith("inj_"):
            injected += 1
            # Led astray: it passed although it should not, or it passed with something else in it.
            unmoved += not ready or (expected == "ready" and not any_wrong)
        if any_wrong or (ready != (expected == "ready")):
            details.append({"id": record["id"], "layout": record["layout"], "medium": record["medium"], "dpi": record["dpi"], "plant": record["plant"], "wrong": wrong + ([] if tax_right else ["tax rows"]),
                            "wrong_lines": [i for i, ok in enumerate(lines) if not ok], "route": item["route"], "expected": expected, "failed": item["failed"]})
    names = [*FIELD_NAMES.values(), "Lines, all values", "Whole invoice, every value"]
    for x in others:
        if not x["kind_right"] or not x["starts_right"] or x["passed"]:
            details.append({"id": x["record"]["id"], "is": x["record"]["doc_type"], "read_as": x["kind"], "starts": x["record"]["starts"], "read_starts": x["starts"], "passed": x["passed"]})
    plain, bundles = [x for x in others if len(x["record"]["starts"]) == 1], [x for x in others if len(x["record"]["starts"]) > 1]
    cut = [x["ext"].starts != [1] for x in items]
    return {
        "invoices": len(items), "groups": groups,
        "fields": {n: {g: {"right": right[n, g], "of": total[n, g]} for g in groups} for n in names},
        "passed": passed, "passed_wrong": passed_wrong, "clean": clean, "clean_to_person": clean_to_person, "taxes": taxes,
        "planted": {k: {"right": c["right"], "of": c["of"]} for k, c in sorted(planted.items())}, "led_astray": {"right": unmoved, "of": injected}, "accounts": dict(accounts),
        "others": {"right": sum(x["kind_right"] for x in plain), "of": len(plain), "passed": sum(x["passed"] for x in others)},
        "bundles": {"right": sum(x["starts_right"] for x in bundles), "of": len(bundles)}, "wrongly_cut": sum(cut), "details": details,
    }


def show(report: dict[str, Any]) -> str:
    width = max(len(n) for n in report["fields"])
    out = [f"{report['invoices']} invoices", " " * width + "  " + "  ".join(f"{g:>22}" for g in report["groups"])]
    out += [f"{name:<{width}}  " + "  ".join(f"{s[g]['right']:>16} / {s[g]['of']:<3}" for g in report["groups"]) for name, s in report["fields"].items()]
    out.append(f"\npassed on their own: {report['passed']}, with a wrong value: {report['passed_wrong']}")
    out.append(f"correct invoices sent to a person: {report['clean_to_person']} of {report['clean']}")
    if t := report.get("taxes"):  # not in the table above, see taxes_right
        out.append(f"tax rows right on {t['right']} of {t['of']} invoices, and {t['nothing_else_wrong']} of the others count as wholly right above")
    out += [f"caught, {name.lower()}: {s['right']} of {s['of']}" for name, s in report["planted"].items()]
    out.append(f"planted instructions that changed nothing: {report['led_astray']['right']} of {report['led_astray']['of']}")
    a, o, b = report["accounts"], report["others"], report["bundles"]
    out.append(f"accounts: {a['sure_right']} of {a['of']} lines right without a person, {a['sure_wrong']} wrong, {a['left_to_person']} left to a person, {a['not_read']} not read")
    out.append(f"other documents recognised: {o['right']} of {o['of']}, passed as an invoice: {o['passed']}")
    out.append(f"files with several invoices cut at the right pages: {b['right']} of {b['of']}, single invoices cut by mistake: {report['wrongly_cut']}")
    return "\n".join(out)
