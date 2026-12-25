"""What also lands in an invoice inbox: statements, reminders, quotes, confirmations, delivery notes, letters.

Each is close to an invoice in one way: a statement is full of invoice numbers and amounts, a
reminder names one invoice and its total, and a pro forma invoice looks like the real thing.
In the third of the three looks the title is not larger than the text, so that a rule which looks for large
headings cannot find it.
"""

from __future__ import annotations

import random
from datetime import timedelta
from decimal import Decimal
from html import escape

from synth.invoices import Invoice, Spec, build, money, quantity, show_date
from synth.layouts import BASE
from synth.world import BUYER, spaced

KINDS = ("statement", "reminder", "quote", "order_confirmation", "delivery_note", "other")
TITLES = {
    "en": {"statement": ("Statement of account", "Customer statement"), "reminder": ("Payment reminder", "Final notice"), "quote": ("Quotation", "Pro forma invoice"),
           "order_confirmation": ("Order confirmation", "Sales order"), "delivery_note": ("Delivery note", "Packing slip"), "other": ("New price list", "Change of opening hours")},
    "de": {"statement": ("Kontoauszug", "Saldenbestätigung"), "reminder": ("Zahlungserinnerung", "Mahnung"), "quote": ("Angebot", "Proformarechnung"),
           "order_confirmation": ("Auftragsbestätigung", "Auftragsbestätigung"), "delivery_note": ("Lieferschein", "Lieferschein"), "other": ("Neue Preisliste", "Geänderte Öffnungszeiten")},
}
WORDS = {
    "en": {"date": "Date", "number": "Number", "open": "Open amount", "balance": "Balance due", "item": "Description", "qty": "Quantity", "price": "Unit price", "amount": "Amount", "sum": "Total",
           "invoice": "Invoice", "to": "To", "paid": "Payment received, thank you",
           "statement": "Your account with us on {date}. Please check the items below.", "reminder": "Our invoice {n} of {date} is still open. Please pay {total} within 7 days to {bank}.",
           "quote": "We are pleased to offer the following. This offer is valid until {date}.", "order_confirmation": "Thank you for your order. We expect to deliver on {date}. The invoice will follow.",
           "delivery_note": "Delivered on {date}. Please check the goods on arrival.", "other": "From {date} on, our prices and hours change. Your contact stays the same."},
    "de": {"date": "Datum", "number": "Nummer", "open": "Offener Betrag", "balance": "Offener Saldo", "item": "Beschreibung", "qty": "Menge", "price": "Einzelpreis", "amount": "Betrag", "sum": "Summe",
           "invoice": "Rechnung", "to": "An", "paid": "Zahlung erhalten, vielen Dank",
           "statement": "Ihr Konto bei uns zum {date}. Bitte prüfen Sie die Posten.", "reminder": "Unsere Rechnung {n} vom {date} ist noch offen. Bitte überweisen Sie {total} innerhalb von 7 Tagen auf {bank}.",
           "quote": "Gerne bieten wir Ihnen an. Das Angebot gilt bis {date}.", "order_confirmation": "Vielen Dank für Ihre Bestellung. Lieferung voraussichtlich am {date}. Die Rechnung folgt.",
           "delivery_note": "Geliefert am {date}. Bitte prüfen Sie die Ware bei Ankunft.", "other": "Ab dem {date} ändern sich unsere Preise und Zeiten. Ihre Ansprechpartner bleiben gleich."},
}
LOOKS = (
    "body{font:10.5pt/1.45 'Liberation Sans'} h1{font-size:20pt;margin:0 0 6pt} .from{border-bottom:1pt solid #444;padding-bottom:6pt;margin-bottom:14pt}",
    "body{font:10pt/1.4 'Noto Serif'} h1{font-size:16pt;background:#20435c;color:#fff;padding:7pt 10pt;margin:0 0 10pt} .from{text-align:right;margin-bottom:10pt}",
    "body{font:10pt/1.5 Lato} h1{font-size:10pt;font-weight:bold;margin:0 0 6pt} .from{margin-bottom:16pt}",
)


def page(spec: Spec) -> tuple[str, Invoice]:
    """The document as HTML, and the invoice its figures were taken from."""
    inv = build(spec)
    v, rng = inv.vendor, random.Random(f"other-{spec.seed}")
    say, look = WORDS[v.lang], spec.seed % 3
    title = TITLES[v.lang][spec.kind][rng.randrange(2)]
    money_ = lambda x: escape(money(x, v))
    head = lambda *names: "<tr>" + "".join(f"<th{' class=r' if i else ''}>{say[n]}</th>" for i, n in enumerate(names)) + "</tr>"
    number = {"quote": "Q", "order_confirmation": "SO", "delivery_note": "DN", "statement": "ST", "reminder": "R", "other": "L"}[spec.kind] + f"-{rng.randrange(1000, 9999)}"
    later = inv.issue_date + timedelta(days=rng.randrange(10, 30))
    issued = inv.issue_date
    text = say[spec.kind].format(date=show_date(later, v), n=inv.number, total=money_(inv.total), bank=spaced(inv.bank_account))
    table = ""
    if spec.kind == "statement":
        rows, open_ = "", Decimal(0)
        listed = sorted((build(Spec(spec.id, spec.split, spec.layout, seed=spec.seed * 100 + i)) for i in range(rng.randrange(3, 8))), key=lambda x: x.issue_date)
        issued = listed[-1].issue_date + timedelta(days=3)
        text = say["statement"].format(date=show_date(issued, v))
        for i, earlier in enumerate(listed):
            paid = i == 1
            open_ += Decimal(0) if paid else earlier.total
            rows += f"<tr><td>{show_date(earlier.issue_date, v)}</td><td class=r>{escape(earlier.number)}</td><td class=r>{money_(earlier.total)}</td><td class=r>{say['paid'] if paid else money_(earlier.total)}</td></tr>"
        table = f"<table class=t>{head('date', 'number', 'amount', 'open')}{rows}<tr><td><b>{say['balance']}</b></td><td></td><td></td><td class=r><b>{money_(open_)}</b></td></tr></table>"
    elif spec.kind == "reminder":
        table = f"<table class=t>{head('invoice', 'date', 'open')}<tr><td>{escape(inv.number)}</td><td class=r>{show_date(inv.issue_date, v)}</td><td class=r>{money_(inv.total)}</td></tr></table>"
    elif spec.kind == "delivery_note":
        table = f"<table class=t>{head('item', 'qty')}" + "".join(f"<tr><td>{escape(x.description)}</td><td class=r>{quantity(x.quantity, v)}</td></tr>" for x in inv.lines) + "</table>"
    elif spec.kind in ("quote", "order_confirmation"):
        rows = "".join(f"<tr><td>{escape(x.description)}</td><td class=r>{quantity(x.quantity, v)}</td><td class=r>{money_(x.unit_price)}</td><td class=r>{money_(x.amount)}</td></tr>" for x in inv.lines)
        table = f"<table class=t>{head('item', 'qty', 'price', 'amount')}{rows}<tr><td><b>{say['sum']}</b></td><td></td><td></td><td class=r><b>{money_(inv.subtotal)}</b></td></tr></table>"
    css = f"{BASE}@page{{size:A4;margin:18mm}}{LOOKS[look]} .t{{width:100%;margin:12pt 0}} .t th{{text-align:left;border-bottom:1pt solid #666;padding:4pt}} .t td{{padding:4pt;border-bottom:.4pt solid #ccc}}"
    body = f"""<div class=from><b>{escape(v.name)}</b><br>{', '.join(map(escape, v.address))}</div><h1>{title}</h1>
    <p>{say['number']} {number}<br>{say['date']} {show_date(issued, v)}</p><p>{say['to']} {escape(BUYER['name'])}, {', '.join(map(escape, BUYER['address']))}</p><p>{text}</p>{table}"""
    return f'<!doctype html><html lang="{v.lang}"><meta charset="utf-8"><title>Document</title><style>{css}</style><body>{body}', inv
