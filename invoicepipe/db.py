"""Tables. Works on SQLite and PostgreSQL."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, String, UniqueConstraint, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, list[Any]: JSON}


class User(Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(120), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20))
    password_hash: Mapped[str] = mapped_column(String(200))


class Vendor(Base):
    __tablename__ = "vendors"
    id: Mapped[str] = mapped_column(String(20), primary_key=True)
    data: Mapped[dict[str, Any]]


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    number: Mapped[str] = mapped_column(String(40), primary_key=True)
    data: Mapped[dict[str, Any]]


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now)
    uploaded_by: Mapped[str] = mapped_column(String(120))
    filename: Mapped[str] = mapped_column(String(200))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(20), default="received", index=True)
    error: Mapped[str | None] = mapped_column(String(400))
    extractor: Mapped[str | None] = mapped_column(String(80))
    document: Mapped[dict[str, Any] | None]
    extraction: Mapped[dict[str, Any] | None]
    checks: Mapped[list[Any] | None]
    usage: Mapped[dict[str, Any] | None]
    vendor_id: Mapped[str | None] = mapped_column(String(20))
    number: Mapped[str | None] = mapped_column(String(80))
    issue_date: Mapped[str | None] = mapped_column(String(10))
    total: Mapped[str | None] = mapped_column(String(30))
    currency: Mapped[str | None] = mapped_column(String(3))
    decided_by: Mapped[str | None] = mapped_column(String(120))
    decided_at: Mapped[str | None] = mapped_column(String(40))
    decision_note: Mapped[str | None] = mapped_column(String(500))
    version: Mapped[int] = mapped_column(default=1)

    __table_args__ = (Index("ix_invoices_vendor_total", "vendor_id", "total"),)

    @property
    def ref(self) -> str:
        return f"R-{self.id:04d}"


class Accepted(Base):
    """One row per vendor and invoice number that may be booked. The primary key is the guarantee
    that an invoice is accepted once, whatever two people or two processes do at the same time."""

    __tablename__ = "accepted"
    vendor_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    number_key: Mapped[str] = mapped_column(String(80), primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), unique=True)


class Edit(Base):
    __tablename__ = "edits"
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    at: Mapped[str] = mapped_column(String(40), default=now)
    user: Mapped[str] = mapped_column(String(120))
    path: Mapped[str] = mapped_column(String(60))
    old: Mapped[str | None] = mapped_column(String(300))
    new: Mapped[str | None] = mapped_column(String(300))


class Export(Base):
    __tablename__ = "exports"
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"))
    target: Mapped[str] = mapped_column(String(20))
    key: Mapped[str] = mapped_column(String(80), unique=True)
    at: Mapped[str] = mapped_column(String(40), default=now)
    user: Mapped[str] = mapped_column(String(120))
    state: Mapped[str] = mapped_column(String(12), default="sending")  # sending, done
    remote_id: Mapped[str | None] = mapped_column(String(80))

    __table_args__ = (UniqueConstraint("invoice_id", "target"),)


class Audit(Base):
    __tablename__ = "audit"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[str] = mapped_column(String(40))
    user: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(40))
    invoice_ref: Mapped[str | None] = mapped_column(String(20))
    detail: Mapped[dict[str, Any]]
    previous: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


def connect(url: str) -> sessionmaker[Session]:
    engine = create_engine(url, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _pragmas(connection, _):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=10000")
            cursor.close()

    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)
