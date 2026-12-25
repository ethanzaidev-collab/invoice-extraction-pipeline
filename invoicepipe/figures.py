"""How the work is going: counts from the running system, not accuracy.

Whether a value was right can only be measured against known answers, see eval/. These
figures say how much a person had to do, and why.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from statistics import median
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from invoicepipe.checks import label
from invoicepipe.db import Audit, Invoice

REASONS = {
    "evidence": "A value could not be confirmed on the page", "required": "A required value was not found", "line_math": "Quantity times price is not the amount",
    "line_text": "A line has no description", "lines": "No line items were found", "lines_sum": "The lines do not add up", "tax_math": "The tax does not match its rate",
    "tax_bases": "The taxed amounts do not add up", "tax_sum": "The taxes do not add up", "line_rates": "The tax rates of the lines do not fit the totals", "total": "The parts do not add up to the total",
    "sign": "The sign does not fit the type of document", "number_style": "Amounts are written in two ways", "answer": "The extractor's answer was malformed",
    "hidden_text": "Hidden text in the file", "text_differs": "The text in the file differs from the page", "dates": "The dates make no sense", "vendor": "The vendor is not on file, or almost",
    "tax_id": "Another tax number", "bank_account": "The bank account has changed", "other_account": "A second bank account on the page", "overlooked": "Something on the page was not picked up",
    "two_numbers": "Two invoice numbers", "number_format": "An unusual invoice number", "terms": "Other payment terms", "currency": "An unusual currency", "unusual_amount": "An unusual amount",
    "duplicate": "Received before", "possible_duplicate": "Possibly received before", "purchase_order": "The purchase order does not fit", "order_items": "Something was not ordered",
    "order_price": "The price is not the agreed one", "order_quantity": "More billed than ordered", "goods_received": "Billed before it arrived", "order_total": "More than the order is worth",
    "large_amount": "Large amount", "account_missing": "No account for a line", "account_unsure": "An account is only a guess", "document_type": "Not an invoice",
    "several_documents": "Several documents in one file", "einvoice": "The e-invoice data is not usable", "einvoice_differs": "The e-invoice data differs",
}


def title(code: str) -> str:
    """What kind of problem this is, in a few words."""
    return REASONS.get(code, code.replace("_", " ").capitalize())


def told(action: str, detail: dict[str, Any]) -> str:
    """An entry of the log in words. The entry itself keeps the plain facts, and an action this does not know is listed as it is."""
    x = detail.get
    if action == "uploaded":
        return f"{x('file')}, {max(1, round(x('bytes', 0) / 1000)):,} KB"
    if action == "checked":
        parts = [title(code) for code in x("failed") or []] + ([f"Values from {x('extractor')}"] if x("extractor") else [])
        if x("input_tokens"):
            parts.append(f"{x('input_tokens'):,} tokens read and {x('output_tokens') or 0:,} written")
        return "".join(f"{part}. " for part in parts).strip()
    if action == "split":
        return "Into " + ", ".join(x("into") or [])
    if action == "corrected":
        return f"{label(x('field', ''))}, from {x('old') or 'nothing'} to {x('new') or 'nothing'}"
    if action in ("approved", "rejected"):
        despite = "".join(f" {title(code)}." for code in x("despite") or [])
        return " ".join(part for part in (f'"{x("note")}"' if x("note") else "", f"Although:{despite}" if despite else "") if part)
    if action in ("failed", "not taken by the ledger"):
        return x("reason") or ""
    if action == "taken back":
        return f'"{x("note")}"'
    if action == "exported again":
        return f"The {str(x('target')).upper()} file of entry {x('file')} once more: " + ", ".join(x("invoices") or [])
    if action == "exported":
        return f"To the ledger, as {x('bill')}" if x("bill") else f"To a {str(x('target')).upper()} file: " + ", ".join(x("invoices") or [])
    return "; ".join(f"{key}: {value}" for key, value in detail.items() if value not in (None, "", []))


def _minutes(start: str, end: str | None) -> float | None:
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() / 60 if end else None


def collect(session: Session) -> dict[str, Any]:
    rows = session.execute(select(Invoice.id, Invoice.status, Invoice.created_at, Invoice.checked_at, Invoice.decided_at, Invoice.decided_by, Invoice.coding, Invoice.vendor_id)
                           .where(Invoice.status != "split")).all()
    status = Counter(r.status for r in rows)
    done = [r for r in rows if r.status not in ("received", "reading")]
    alive = {f"R-{r.id:04d}" for r in rows}
    # The first result counts. What a person repaired later was still a reason to stop.
    reasons: Counter[str] = Counter()
    for entry in session.scalars(select(Audit).where(Audit.action == "checked")):
        if entry.invoice_ref in alive and entry.detail.get("result") != "ready":
            reasons.update(set(entry.detail.get("failed", [])))
    lines = [x for r in rows for x in (r.coding or []) if r.vendor_id]
    chosen = [x for x in lines if x.get("by")]
    waiting = [r for r in rows if r.status in ("needs_review", "high_risk")]
    by_people = [m for r in rows if r.status in ("approved", "rejected") and (m := _minutes(r.created_at, r.decided_at)) is not None]
    machine = [m * 60 for r in done if (m := _minutes(r.created_at, r.checked_at)) is not None]
    return {
        "checked": len(done), "in_progress": len(rows) - len(done), "passed": status["ready"], "approved": status["approved"], "rejected": status["rejected"],
        "waiting": len(waiting), "duplicates": status["duplicate"], "failed": status["failed"],
        "reasons": [{"code": code, "text": title(code), "count": n} for code, n in reasons.most_common()],
        "oldest_waiting": min((r.created_at for r in waiting), default=None),
        "seconds_to_check": round(median(machine), 1) if machine else None, "minutes_to_decide": round(median(by_people), 1) if by_people else None,
        "lines": len(lines), "lines_sure": sum(bool(x["sure"]) and not x.get("by") for x in lines), "lines_chosen": len(chosen),
    }
