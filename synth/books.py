"""What the buyer's bookkeeping knows: accounts, how items were booked before, orders, deliveries, rules."""

from __future__ import annotations

import random
from decimal import ROUND_CEILING, Decimal

from synth import world
from synth.invoices import Invoice, cents

ACCOUNTS = {
    "5010": "Timber and sheet goods", "5020": "Fixings and hardware", "5030": "Lighting", "5040": "Paint and wall coverings", "5050": "Metalwork",
    "5060": "Fabrics", "5070": "Glass", "5080": "Plumbing fittings", "5090": "Electrical material", "5200": "Subcontracted work",
    "6100": "Freight and couriers", "6200": "Office supplies", "6210": "Office furniture", "6300": "Software subscriptions",
    "6310": "Training", "6400": "Tools", "6410": "Tool hire", "6500": "Cleaning and waste",
}
# The account of a vendor's usual goods, then the items that belong elsewhere.
USUAL = {"V01": "5010", "V02": "5020", "V03": "5030", "V04": "5040", "V05": "5050", "V06": "5060", "V07": "6100", "V08": "5070", "V09": "6200", "V10": "5080",
         "V11": "5090", "V12": "6300", "V13": "6400", "V14": "6500"}
ELSEWHERE = {
    "Rivet gun, professional": "6400", "Driver 24 V 100 W": "5090", "Roller set, 9 inch": "6400", "Montagearbeiten, Stunde": "5200", "Schraubensatz groß": "5020",
    "Fabric cutting service": "5200", "Shower screen hardware kit": "5080", "Silicone, clear, case of 12": "5020", "On-site measuring visit": "5200",
    "Task chair, mesh back": "6210", "Standing desk frame": "6210", "Whiteboard 120 x 90": "6210", "Fachbuch Elektroinstallation": "6310",
    "Montage vor Ort, Stunde": "5200", "Onboarding session, remote": "6310", "Tool hire, day rate": "6410",
}
NEVER_BOUGHT = {"On-site measuring visit", "Emergency exit luminaire"}  # no earlier line, so nobody can know the account
DISPUTED = {"Rivet gun, professional": ("6400", 3, "5020", 3)}  # people booked it both ways
SERVICES = ("Stunde", "service", "visit", "Same-day", "transfer", "collection", "surcharge", "Document run", "Waiting time", "lift", "session", "support", "access",
            "portal", "plan, seat", "credits", "Storage add-on", "log export", "hire", "clean", "cleaning", "shampoo", "removal", "Polishing", "dusting", "Prüfprotokoll")

RULES = {
    "price_tolerance": {"percent": "2", "most": "25.00"},
    "passes_alone_up_to": {"USD": "30000", "GBP": "25000", "EUR": "28000", "SGD": "40000"},
    "approval_limits": {"reviewer": {"USD": "5000", "GBP": "4000", "EUR": "4500", "SGD": "6500"}},
    "second_person": True,
}
# Faults that are in the order or the delivery and not on the invoice.
ORDER_PLANTS = ("po_price", "po_extra_item", "po_overbilled", "po_not_received")


def account_of(vendor_id: str, description: str) -> str:
    return ELSEWHERE.get(description, USUAL[vendor_id])


def is_service(description: str) -> bool:
    return any(word in description for word in SERVICES)


def nobody_knows(description: str) -> bool:
    return description in NEVER_BOUGHT or description in DISPUTED


def history() -> list[dict]:
    """How often each item was booked to which account. Here and there somebody chose the wrong one."""
    out = []
    for vendor in world.VENDORS:
        rng = random.Random(f"booked-{vendor.id}")
        for description, _, _ in vendor.items:
            uses, slip = rng.randint(3, 11), rng.random() < 0.15
            if description in NEVER_BOUGHT:
                continue
            right = account_of(vendor.id, description)
            parts = [(right, uses)]
            if description in DISPUTED:
                a, n, b, m = DISPUTED[description]
                parts = [(a, n), (b, m)]
            elif slip and uses >= 6 and len({account_of(vendor.id, d) for d, _, _ in vendor.items}) > 1:
                parts.append((USUAL[vendor.id] if right != USUAL[vendor.id] else "6200", 1))
            out += [{"vendor_id": vendor.id, "description": description, "account": account, "uses": n} for account, n in parts]
    return out


def _plain(value: Decimal) -> str:
    return f"{value.normalize():f}"


def orders(invoices: list[Invoice]) -> tuple[list[dict], list[dict]]:
    """Purchase orders and goods receipts for every invoice that names an order."""
    found: dict[str, dict] = {}
    receipts: list[dict] = []
    for inv in invoices:
        plant = inv.spec.plant
        if not inv.po_number or plant == "po_unknown" or inv.spec.duplicate_of or inv.po_number in found:
            continue
        lines = [{"description": x.description, "quantity": _plain(x.quantity), "unit_price": f"{x.unit_price:.2f}", "service": is_service(x.description)} for x in inv.lines]
        net = sum((cents(x.quantity * x.unit_price) for x in inv.lines), Decimal(0))
        if plant == "outlier":  # three zeros too many are not what was ordered
            for line in lines:
                line["quantity"] = _plain(Decimal(line["quantity"]) / 1000)
            net = cents(net / 1000)
        first = lines[0]["description"]
        if plant == "po_wrong_total":  # the vendor billed more than was ordered
            net = cents(net * Decimal("0.8"))
            lines[0]["quantity"] = _plain((inv.lines[0].quantity * Decimal("0.5")).quantize(Decimal(1)))
        if plant == "po_price":  # agreed at nine tenths of what is billed
            for line in lines:
                if line["description"] == first:
                    line["unit_price"] = f"{cents(Decimal(line['unit_price']) * Decimal('0.9')):.2f}"
            net = sum((Decimal(x["quantity"]) * Decimal(x["unit_price"]) for x in lines), Decimal(0))
        if plant == "po_extra_item":  # nobody ordered the last item
            lines = [x for x in lines if x["description"] != lines[-1]["description"]]
        if plant == "po_overbilled":  # half of the first item was billed before
            lines[0]["billed"] = _plain((Decimal(lines[0]["quantity"]) / 2).to_integral_value(ROUND_CEILING))
        found[inv.po_number] = {"number": inv.po_number, "vendor_id": inv.vendor.id, "currency": inv.currency, "net_total": f"{cents(net):.2f}", "lines": lines}

        rng = random.Random(f"received-{inv.po_number}")
        goods: dict[str, Decimal] = {}
        for line in lines:
            if not line["service"]:
                goods[line["description"]] = goods.get(line["description"], Decimal(0)) + Decimal(line["quantity"])
        if plant == "po_not_received":
            goods[first] = (goods[first] / 2).to_integral_value(ROUND_CEILING) - 1
        split = {d: (q * Decimal(rng.choice(("0.5", "1", "1")))).to_integral_value(ROUND_CEILING) if q > 1 and q == q.to_integral_value() else q for d, q in goods.items()}
        for part, quantities in enumerate((split, {d: q - split[d] for d, q in goods.items()}), 1):
            arrived = [{"description": d, "quantity": _plain(q)} for d, q in quantities.items() if q > 0]
            if arrived:
                receipts.append({"number": f"GR-{inv.po_number[3:]}-{part}", "po_number": inv.po_number, "lines": arrived})
    return [found[k] for k in sorted(found)], sorted(receipts, key=lambda r: r["number"])
