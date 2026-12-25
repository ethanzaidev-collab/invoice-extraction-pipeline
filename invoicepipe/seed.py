"""Fill an empty database with the demo company's vendors, purchase orders and users."""

from __future__ import annotations

import json
from pathlib import Path

from argon2 import PasswordHasher
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from invoicepipe.config import ROOT
from invoicepipe.db import PurchaseOrder, User, Vendor

DEMO_PASSWORD = "demo"  # these four people do not exist and the app listens on this computer only
DEMO_USERS = (
    ("cora@quillfennel.example", "Cora Lind", "clerk"),
    ("ravi@quillfennel.example", "Ravi Osei", "reviewer"),
    ("mara@quillfennel.example", "Mara Voss", "manager"),
    ("abel@quillfennel.example", "Abel Quist", "auditor"),
)


def seed(sessions: sessionmaker[Session], data: Path = ROOT / "data") -> None:
    with sessions.begin() as session:
        if session.scalar(select(func.count()).select_from(User)):
            return
        hashed = PasswordHasher().hash(DEMO_PASSWORD)
        for email, name, role in DEMO_USERS:
            session.add(User(email=email, name=name, role=role, password_hash=hashed))
        for vendor in json.loads((data / "vendors.json").read_text(encoding="utf-8")):
            session.add(Vendor(id=vendor["id"], data=vendor))
        for order in json.loads((data / "purchase_orders.json").read_text(encoding="utf-8")):
            session.add(PurchaseOrder(number=order["number"], data=order))
