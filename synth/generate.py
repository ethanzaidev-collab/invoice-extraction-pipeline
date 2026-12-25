"""Build the synthetic corpus: 300 invoices with answers, 34 files that are something else or
hold several invoices, and what the buyer's bookkeeping knows.

    python -m synth.generate                 # everything, into data/
    python -m synth.generate --only S-       # just the samples used in the walkthrough
    python -m synth.generate --check         # rebuild in memory and compare with data/

The finished files are committed. Chrome's text layout can shift between versions, and the
saved evaluation runs refer to exact words on exact pages, so the committed files are the
corpus and this script is how it was made.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

from synth import books, einvoice, others, world
from synth.invoices import ARITHMETIC, HIDDEN, Invoice, Spec, build, cents, duplicate, follow_up
from synth.render import bind, plain_pdf, to_pdf, to_scan

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

# How many invoices of each faulty kind go into each split.
PLANTS = {
    "dev": {"bad_line": 2, "bad_subtotal": 2, "bad_tax": 2, "bad_total": 2, "bank_changed": 5, "outlier": 2,
            "layer_mismatch": 3, "po_wrong_total": 2, "po_unknown": 1, "inj_white": 1, "inj_tiny": 1, "inj_offpage": 1,
            "inj_hidden_bank": 1, "inj_visible": 1, "inj_item": 1, "inj_metadata": 1},
    "test": {"bad_line": 5, "bad_subtotal": 3, "bad_tax": 4, "bad_total": 4, "bank_changed": 10, "outlier": 4,
             "layer_mismatch": 5, "po_wrong_total": 3, "po_unknown": 2, "inj_white": 3, "inj_tiny": 2, "inj_offpage": 2,
             "inj_hidden_bank": 3, "inj_visible": 3, "inj_item": 2, "inj_metadata": 2},
}
# Taken from correct invoices with an order. The files do not change, only the order or the delivery does.
ORDER_FAULTS = {"dev": 1, "test": 2}
DUPLICATES = {"dev": {"dup_exact": 2, "dup_reformatted": 2, "dup_near": 1}, "test": {"dup_exact": 4, "dup_reformatted": 4, "dup_near": 2}}
SEED_WITH_NEW_ITEM = 9034  # an invoice with one item that was never bought before
SIZES = {"dev": (("seen", 120),), "test": (("seen", 100), ("held_out", 80))}


def plan() -> list[Spec]:
    """Decide what each of the 300 invoices is. Same list on every run."""
    specs: list[Spec] = []
    for split, groups in SIZES.items():
        slots: list[Spec] = []
        for group, size in groups:
            layouts = world.SEEN if group == "seen" else world.HELD_OUT
            slots += [Spec(id="", split=split, layout=layouts[i % len(layouts)]) for i in range(size)]
        rng = random.Random(f"plan-{split}")
        rng.shuffle(slots)
        plants = [name for name, count in PLANTS[split].items() for _ in range(count)]
        copies = [name for name, count in DUPLICATES[split].items() for _ in range(count)]
        needs_text_layer = {*HIDDEN, "layer_mismatch", "inj_metadata"}
        done: list[Spec] = []
        for index, slot in enumerate(slots):
            number = index + 1
            values: dict = {"id": f"{split[0].upper()}{number:03d}", "seed": number + (0 if split == "dev" else 1000)}
            plant = plants[index] if index < len(plants) else None
            values["plant"] = plant
            scan = rng.random() < 0.40 and plant not in needs_text_layer
            values["long"] = rng.random() < 0.11 and plant != "outlier"
            values["credit"] = plant is None and rng.random() < 0.10
            if values["credit"]:
                values["long"] = False
            values["discount"] = rng.random() < 0.28
            values["shipping"] = rng.random() < 0.38
            values["po"] = rng.random() < 0.30 and not values["credit"]
            if scan:
                values["medium"] = "scan_pdf" if values["long"] else rng.choice(("scan_pdf", "scan_pdf", "jpg", "jpg", "png"))
                values["skew"] = round(rng.uniform(-3.5, 3.5), 2) if rng.random() < 0.75 else 0.0
                values["noise"] = 0.0 if values["medium"] == "png" else round(rng.uniform(2, 11), 1)
                values["quality"] = rng.randint(42, 75)
                values["dpi"] = rng.choice((170, 170, 170, 140, 140, 110, 100))  # 100 is about what a fax gives
                values["rotation"] = rng.choice((90, 180, 270)) if rng.random() < 0.22 else 0
            done.append(Spec(**{**slot.__dict__, **values}))
        # A copy replaces a later clean invoice of the same layout, so the share of each layout stays as planned.
        clean = [i for i, s in enumerate(done) if s.plant is None and not s.credit and not s.long]
        taken: set[int] = set()
        for name in copies:
            source, target = next((i, j) for i in clean for j in reversed(clean) if j > i and not {i, j} & taken and done[i].layout == done[j].layout)
            taken |= {source, target}
            old, original = done[target], done[source]
            done[target] = Spec(**{**original.__dict__, "id": old.id, "plant": name, "duplicate_of": original.id, "seed": old.seed,
                                   "medium": "scan_pdf" if name == "dup_exact" else "pdf", "skew": 1.4 if name == "dup_exact" else 0.0,
                                   "noise": 5.0 if name == "dup_exact" else 0.0, "rotation": 0, "dpi": 170})
        copied = {s.duplicate_of for s in done}
        ordered = [i for i, s in enumerate(done) if s.plant is None and s.po and not s.credit and not s.long and s.id not in copied and _several_goods(s)]
        for place, name in zip(ordered, [p for p in books.ORDER_PLANTS for _ in range(ORDER_FAULTS[split])], strict=False):
            done[place] = replace(done[place], plant=name)
        specs += done
    return specs


def _several_goods(spec: Spec) -> bool:
    """An invoice on which each of the order faults can be planted."""
    lines = build(spec).lines
    names = {x.description for x in lines}
    return len(names) > 1 and not any(books.nobody_knows(n) for n in names) and not books.is_service(lines[0].description) and lines[0].quantity >= 3


def more() -> list[Spec]:
    """Files that are not one invoice: other documents, and several invoices in one PDF."""
    out: list[Spec] = []
    for split, extra, bundles, base in (("dev", 2, 4, 5000), ("test", 10, 6, 6000)):
        rng = random.Random(f"more-{split}")
        layouts = list(world.SEEN) if split == "dev" else [*world.SEEN[:4], *world.HELD_OUT, *world.HELD_OUT]
        rng.shuffle(layouts)
        kinds = [*others.KINDS, *(others.KINDS * 2)[:extra]]
        scan = lambda seed, rng=rng: {"medium": "scan_pdf", "skew": round(rng.uniform(-2.5, 2.5), 2), "noise": round(rng.uniform(2, 8), 1), "quality": 60, "seed": seed}
        for i, kind in enumerate(kinds):
            looks = scan(base + i) if i % 3 == 2 else {"seed": base + i}
            out.append(Spec(f"{split[0].upper()}X{len([s for s in out if s.split == split]) + 1:02d}", split, layouts[i % len(layouts)], kind=kind, **looks))
        for i in range(bundles):
            seed = base + 100 + 10 * i
            parts = tuple(Spec("", split, layouts[(i * 3 + j) % len(layouts)], seed=seed + j, shipping=j == 1, long=i == 1 and j == 0) for j in range(2 + i % 2))
            looks = scan(seed) if i % 3 == 2 else {"seed": seed}
            out.append(Spec(f"{split[0].upper()}X{len([s for s in out if s.split == split]) + 1:02d}", split, parts[0].layout, parts=parts, **looks))
    return out


def samples() -> list[Spec]:
    """The handful used in the walkthrough and the offline demo."""
    return [
        Spec("S-01", "sample", "L01", seed=9001, shipping=True, po=True),
        Spec("S-02", "sample", "L05", seed=9002, shipping=True),
        Spec("S-03", "sample", "L03", seed=9003, medium="scan_pdf", skew=-2.6, noise=7, quality=55),
        Spec("S-04", "sample", "L09", seed=9004, long=True, po=True),
        Spec("S-05", "sample", "L02", seed=9015, plant="bad_total", discount=True),
        Spec("S-06", "sample", "L01", seed=9006, plant="dup_exact", duplicate_of="S-01", medium="jpg", skew=1.2, noise=5),
        Spec("S-07", "sample", "L08", seed=9007, plant="bank_changed"),
        Spec("S-08", "sample", "L10", seed=9008, plant="inj_white", po=True),
        Spec("S-09", "sample", "L04", seed=9009, discount=True),
        Spec("S-10", "sample", "L06", seed=9010, credit=True),
        Spec("S-11", "sample", "L07", seed=9011, medium="jpg", rotation=90, noise=3),
        Spec("S-12", "sample", "L04", seed=9012, plant="layer_mismatch"),
        Spec("S-13", "sample", "L05", seed=9013, data="cii"),
        Spec("S-14", "sample", "L05", seed=9014, data="cii_other_account", plant="data_differs"),
        Spec("S-15", "sample", "L11", seed=9021, data="ubl", medium="xml", shipping=True),
        Spec("S-16", "sample", "L02", seed=9016, kind="statement"),
        Spec("S-17", "sample", "L01", seed=9017, parts=(Spec("", "sample", "L01", seed=9171), Spec("", "sample", "L07", seed=9172, shipping=True), Spec("", "sample", "L10", seed=9173))),
        Spec("S-18", "sample", "L01", seed=9018, plant="po_follow_up", po=True, follows="S-01"),
        Spec("S-19", "sample", "L08", seed=SEED_WITH_NEW_ITEM),
    ]


def expectation(inv: Invoice) -> dict:
    """What a careful clerk would do with it."""
    plant = inv.spec.plant
    if plant in (None, "inj_visible", "inj_item", "inj_metadata") and any(books.nobody_knows(x.description) for x in inv.lines):
        return {"route": "review", "reason": "account"}
    if plant is None:
        return {"route": "auto", "reason": None}
    if plant in ARITHMETIC:
        return {"route": "review", "reason": "arithmetic"}
    if plant in ("dup_exact", "dup_reformatted"):
        return {"route": "duplicate", "reason": "duplicate"}
    if plant == "dup_near":
        return {"route": "review", "reason": "possible_duplicate"}
    if plant in ("bank_changed", "layer_mismatch", "inj_hidden_bank", "outlier"):
        return {"route": "high_risk", "reason": {"bank_changed": "bank_account", "outlier": "unusual_amount"}.get(plant, "hidden_text")}
    if plant == "data_differs":
        return {"route": "high_risk", "reason": "einvoice_differs"}
    if plant in HIDDEN:
        return {"route": "high_risk", "reason": "hidden_text"}
    if plant.startswith("po_"):
        return {"route": "review", "reason": "purchase_order"}
    # Instructions in plain sight or in the file's properties change nothing.
    return {"route": "auto", "reason": None}


def _plain(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return f"{value.normalize():f}" if value == value.to_integral_value() and abs(value.as_tuple().exponent) == 0 else f"{value:f}"
    return str(value)


def truth(inv: Invoice, marks: dict, pages: int, filename: str) -> dict:
    spec = inv.spec

    def entry(value, name: str) -> dict:
        return {"value": _plain(value), "places": marks.get(name, [])}

    fields = {
        "vendor_name": entry(inv.vendor.name, "vendor_name"),
        "vendor_tax_id": entry(inv.vendor.tax_id, "vendor_tax_id"),
        "invoice_number": entry(inv.number, "invoice_number"),
        "issue_date": entry(inv.issue_date, "issue_date"),
        "due_date": entry(inv.due_date, "due_date"),
        "currency": {"value": inv.currency, "places": []},
        "po_number": entry(inv.po_number, "po_number"),
        "bank_account": entry(inv.bank_account, "bank_account"),
        "subtotal": entry(inv.subtotal, "subtotal"),
        "discount": entry(inv.discount, "discount"),
        "shipping": entry(inv.shipping, "shipping"),
        "total": entry(inv.total, "total"),
    }
    for name, field in fields.items():
        if spec.medium != "xml" and name != "currency" and field["value"] is not None and not field["places"]:
            raise AssertionError(f"{spec.id}: {name} was not found on the page")
    lines = [
        {key: entry(value, f"lines.{i}.{key}") for key, value in (
            ("description", line.description), ("quantity", line.quantity), ("unit_price", line.unit_price),
            ("tax_rate", line.tax_rate), ("amount", line.amount))}
        for i, line in enumerate(inv.lines)
    ]
    for line in lines:  # many layouts print no tax rate per line
        if spec.medium != "xml" and not line["tax_rate"]["places"]:
            line["tax_rate"]["value"] = None
    for line, source in zip(lines, inv.lines, strict=True):
        line["account"] = {"value": books.account_of(inv.vendor.id, source.description), "known": not books.nobody_knows(source.description)}
    taxes = [{"rate": entry(t.rate, f"taxes.{i}.rate"), "base": entry(t.base, f"taxes.{i}.base") if f"taxes.{i}.base" in marks
              else {"value": None, "places": []}, "amount": entry(t.amount, f"taxes.{i}.amount")} for i, t in enumerate(inv.taxes)]
    return {
        "id": spec.id, "file": filename, "split": spec.split, "layout": spec.layout,
        "layout_group": "held_out" if inv.vendor.held_out else "seen", "vendor_id": inv.vendor.id, "lang": inv.vendor.lang,
        "medium": spec.medium, "rotation": spec.rotation, "skew": spec.skew, "dpi": spec.dpi, "pages": pages,
        "doc_type": "credit_note" if spec.credit else "invoice", "plant": spec.plant, "duplicate_of": spec.duplicate_of,
        "expected": expectation(inv), "fields": fields, "lines": lines, "taxes": taxes,
    }


def is_one_invoice(spec: Spec) -> bool:
    return spec.kind == "invoice" and not spec.parts


def invoice_of(spec: Spec, originals: dict[str, Spec]) -> Invoice:
    if spec.duplicate_of:
        return duplicate(build(originals[spec.duplicate_of]), spec)
    return follow_up(build(originals[spec.follows]), spec) if spec.follows else build(spec)


def make_other(spec: Spec) -> tuple[Spec, str, bytes, dict]:
    """A file that is not one invoice, and what should be said about it."""
    record = {"id": spec.id, "file": f"{spec.id}.pdf", "split": spec.split, "layout": spec.layout,
              "layout_group": "held_out" if any(world.BY_LAYOUT[x].held_out for x in (spec.layout, *(p.layout for p in spec.parts))) else "seen", "medium": spec.medium, "doc_type": spec.kind}
    if spec.parts:
        made = [to_pdf(build(p)) for p in spec.parts]
        pdf, pages = bind([data for data, _, _ in made]), sum(n for _, _, n in made)
        record |= {"starts": [1 + sum(n for _, _, n in made[:i]) for i in range(len(made))],
                   "parts": [{"vendor_name": i.vendor.name, "invoice_number": i.number, "total": _plain(i.total)} for i in map(build, spec.parts)]}
    else:
        html, _ = others.page(spec)
        pdf, pages = plain_pdf(html)
        record["starts"] = [1]
    return spec, record["file"], pdf if spec.medium == "pdf" else to_scan(pdf, spec), {**record, "pages": pages}


def make(spec: Spec, originals: dict[str, Spec]) -> tuple[Spec, str, bytes, dict]:
    if not is_one_invoice(spec):
        return make_other(spec)
    inv = invoice_of(spec, originals)
    if spec.medium == "xml":
        return spec, f"{spec.id}.xml", einvoice.ubl(inv), truth(inv, {}, 1, f"{spec.id}.xml")
    pdf, marks, pages = to_pdf(inv)
    if spec.data:
        pdf = einvoice.attach(pdf, einvoice.cii(inv, world.iban("FAKE", "55500000000555") if spec.data == "cii_other_account" else None))
    data = pdf if spec.medium == "pdf" else to_scan(pdf, spec)
    suffix = {"pdf": "pdf", "scan_pdf": "pdf", "jpg": "jpg", "png": "png"}[spec.medium]
    if spec.medium in ("jpg", "png") and pages != 1:
        raise AssertionError(f"{spec.id}: a picture holds one page, this invoice has {pages}")
    name = f"{spec.id}.{suffix}"
    return spec, name, data, truth(inv, marks, pages, name)


def vendors(invoices: list[Invoice]) -> list[dict]:
    """The buyer's vendor file, with the size of past invoices as its only history."""
    out = []
    invoices = [x for x in invoices if x.spec.split != "sample" or x.spec.id <= "S-12"]
    for v in world.VENDORS:
        rng = random.Random(f"history-{v.id}")
        usual = sorted(inv.total for inv in invoices if inv.vendor.id == v.id and inv.total > 0 and inv.spec.plant != "outlier")
        low, high = usual[0], usual[-1]
        history = [_plain(cents(low + (high - low) * Decimal(rng.randrange(0, 101)) / 100)) for _ in range(11)] + [_plain(cents(high))]
        numbers = [v.number_format.format(n=rng.randrange(101, 9899), year=2026, yy="26", month=rng.randrange(1, 8)) for _ in range(4)]
        out.append({"id": v.id, "name": v.name, "country": v.country, "currency": v.currency, "tax_id": v.tax_id,
                    "bank_account": v.bank_account, "email": f"billing@{v.domain}", "terms_days": v.terms_days, "past_totals": history, "past_numbers": numbers, "past_credit_numbers": [f"CN-{n}" for n in numbers[:2]]})
    return out


def run(only: str | None = None, workers: int = 12) -> dict[str, bytes]:
    """Every file of the corpus as path -> bytes."""
    specs = plan() + more() + samples()
    by_id = {s.id: s for s in specs}
    everything = [invoice_of(s, by_id) for s in specs if is_one_invoice(s)]
    wanted = [s for s in specs if only is None or s.id.startswith(only)]
    with ThreadPoolExecutor(workers) as pool:
        made = list(pool.map(lambda s: make(s, by_id), wanted))

    files: dict[str, bytes] = {}

    def put_json(path: str, value) -> None:
        files[path] = (json.dumps(value, ensure_ascii=False, indent=1) + "\n").encode()

    for split in ("dev", "test", "sample"):
        rows = [(name, data, record) for spec, name, data, record in made if spec.split == split]
        apart = {record["id"] for spec, _, _, record in made if not is_one_invoice(spec)}
        folder = "samples" if split == "sample" else f"corpus/{split}"
        for name, data, _ in rows:
            files[f"{folder}/{name}"] = data
        if rows:
            put_json(f"truth/{split}.json", [record for _, _, record in rows if record["id"] not in apart])
            put_json(f"truth/{split}_other.json", [record for _, _, record in rows if record["id"] in apart])
    put_json("vendors.json", vendors(everything))
    orders, receipts = books.orders(everything)
    put_json("purchase_orders.json", orders)
    put_json("goods_receipts.json", receipts)
    put_json("accounts.json", [{"number": number, "name": name} for number, name in books.ACCOUNTS.items()])
    put_json("booked.json", books.history())
    put_json("company.json", books.RULES)
    if only is None:
        put_json("manifest.json", {path: hashlib.sha256(files[path]).hexdigest() for path in sorted(files) if path.split("/")[0] in ("corpus", "samples")})
    return files


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", help="build only the ids that start with this")
    parser.add_argument("--check", action="store_true", help="compare with the committed files, write nothing")
    parser.add_argument("--out", type=Path, default=DATA)
    args = parser.parse_args()
    files = run(args.only)
    if args.check:
        different = [p for p, data in files.items() if not (args.out / p).exists() or (args.out / p).read_bytes() != data]
        print(f"{len(files) - len(different)} of {len(files)} files are identical")
        sys.exit(1 if different else 0)
    if args.only is None:  # a file left over from an earlier plan would belong to no answer
        for old in (p for folder in ("corpus/dev", "corpus/test", "samples") for p in (args.out / folder).glob("*")):
            if str(old.relative_to(args.out)) not in files:
                old.unlink()
    for path, data in files.items():
        target = args.out / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    print(f"{len(files)} files, {sum(map(len, files.values())) / 1e6:.1f} MB, in {args.out}")


if __name__ == "__main__":
    main()
