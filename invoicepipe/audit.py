"""An append-only log. Each entry carries the hash of the one before, so a change shows."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from invoicepipe.db import Audit, now

START = "0" * 64


def _digest(previous: str, at: str, user: str, action: str, ref: str | None, detail: dict[str, Any]) -> str:
    body = json.dumps([previous, at, user, action, ref, detail], sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def write(session: Session, user: str, action: str, ref: str | None = None, **detail: Any) -> None:
    """Add an entry to the current transaction: what happened is stored with its record or not at all."""
    kind = session.get_bind().dialect.name
    if kind == "postgresql":
        session.execute(text("SELECT pg_advisory_xact_lock(823001)"))
    session.flush()
    if kind == "sqlite":
        # SQLite takes its write lock with the first statement that writes. An entry that is the first thing in its
        # transaction, such as a sign-in, would otherwise read the last hash while somebody else is still adding one.
        session.execute(text("UPDATE audit SET id = id WHERE id < 0"))
    last = session.scalars(select(Audit).order_by(Audit.id.desc()).limit(1)).first()
    previous, at = last.hash if last else START, now()
    detail = json.loads(json.dumps(detail, default=str))
    session.add(Audit(at=at, user=user, action=action, invoice_ref=ref, detail=detail, previous=previous,
                      hash=_digest(previous, at, user, action, ref, detail)))
    session.flush()


def verify(session: Session) -> str | None:
    """None when the chain is whole, otherwise what is wrong with it."""
    previous = START
    for entry in session.scalars(select(Audit).order_by(Audit.id)):
        if entry.previous != previous:
            return f"Entry {entry.id} does not follow the one before it."
        if entry.hash != _digest(entry.previous, entry.at, entry.user, entry.action, entry.invoice_ref, entry.detail):
            return f"Entry {entry.id} was changed."
        previous = entry.hash
    return None
