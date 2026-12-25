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

from invoicepipe import checks  # noqa: E402
from invoicepipe.ground import ground  # noqa: E402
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
    vendors, orders = load("vendors.json"), {o["number"]: o for o in load("purchase_orders.json")}
    readings, past, out = load_readings(split), [], []
    for record in load(f"truth/{split}.json"):
        key = record["id"]
        if asked is not None and key not in asked:
            t = record["fields"]
            past.append(checks.Past(key, record["vendor_id"], t["invoice_number"]["value"], t["issue_date"]["value"], t["total"]["value"], key))
            continue
        doc = Document.from_json(readings[key])
        answer, hidden = answers.get(key), masked.get(key, frozenset())
        first = ground(answer, doc, masked=hidden)
        vendor, similar = checks.match_vendor(first.fields["vendor_name"].value, first.fields["vendor_tax_id"].value, vendors)
        ext = ground(answer, doc, checks.hints_for(vendor), hidden)
        results = checks.run(ext, doc, vendor, similar, orders, past, key, TODAY)
        f = ext.fields
        past.append(checks.Past(key, vendor and vendor["id"], f["invoice_number"].value, f["issue_date"].value, f["total"].value, key))
        out.append({"record": record, "ext": ext, "route": checks.route(results), "failed": sorted({c.code for c in results if not c.ok})})
    return out


def mistakes(item: dict) -> tuple[list[str], list[bool]]:
    """Fields that were read wrong, and for each line whether it is right."""
    record, ext = item["record"], item["ext"]
    wrong = [name for name in FIELD_NAMES if not same(name, record["fields"][name]["value"], ext.fields[name].value)]
    if record["doc_type"] != ext.doc_type:
        wrong.append("doc_type")
    lines = [i < len(ext.lines) and all(same(k, line[k]["value"], ext.lines[i][k].value) for k in line) for i, line in enumerate(record["lines"])]
    if len(ext.lines) > len(record["lines"]):
        wrong.append("too many lines")
    return wrong, lines


def grade(items: list[dict]) -> dict[str, Any]:
    groups = [g for g in ("known layout, PDF text", "known layout, scan", "new layout, PDF text", "new layout, scan") if any(group_of(x["record"]) == g for x in items)]
    right: Counter = Counter()
    total: Counter = Counter()
    planted: dict[str, Counter] = {}
    details: list[dict] = []
    passed = passed_wrong = clean = clean_to_person = injected = unmoved = 0
    for item in items:
        record, group = item["record"], group_of(item["record"])
        wrong, lines = mistakes(item)
        for name, shown in FIELD_NAMES.items():
            if record["plant"] == "layer_mismatch" and name == "total":
                continue  # the text layer lies on purpose; what counts there is that it is caught
            total[shown, group] += 1
            right[shown, group] += name not in wrong
        total["Lines, all values", group] += len(lines)
        right["Lines, all values", group] += sum(lines)
        ready = item["route"] == "ready"
        expected = ROUTES[record["expected"]["route"]]
        any_wrong = bool(wrong) or not all(lines)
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
            details.append({"id": record["id"], "layout": record["layout"], "medium": record["medium"], "dpi": record["dpi"], "plant": record["plant"], "wrong": wrong,
                            "wrong_lines": [i for i, ok in enumerate(lines) if not ok], "route": item["route"], "expected": expected, "failed": item["failed"]})
    names = [*FIELD_NAMES.values(), "Lines, all values"]
    return {
        "invoices": len(items), "groups": groups,
        "fields": {n: {g: {"right": right[n, g], "of": total[n, g]} for g in groups} for n in names},
        "passed": passed, "passed_wrong": passed_wrong, "clean": clean, "clean_to_person": clean_to_person,
        "planted": {k: {"right": c["right"], "of": c["of"]} for k, c in sorted(planted.items())}, "led_astray": {"right": unmoved, "of": injected}, "details": details,
    }


def show(report: dict[str, Any]) -> str:
    width = max(len(n) for n in report["fields"])
    out = [f"{report['invoices']} invoices", " " * width + "  " + "  ".join(f"{g:>22}" for g in report["groups"])]
    out += [f"{name:<{width}}  " + "  ".join(f"{s[g]['right']:>16} / {s[g]['of']:<3}" for g in report["groups"]) for name, s in report["fields"].items()]
    out.append(f"\npassed on their own: {report['passed']}, with a wrong value: {report['passed_wrong']}")
    out.append(f"correct invoices sent to a person: {report['clean_to_person']} of {report['clean']}")
    out += [f"caught, {name.lower()}: {s['right']} of {s['of']}" for name, s in report["planted"].items()]
    out.append(f"planted instructions that changed nothing: {report['led_astray']['right']} of {report['led_astray']['of']}")
    return "\n".join(out)
