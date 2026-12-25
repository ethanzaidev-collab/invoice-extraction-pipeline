"""Fill an empty database with what the demo company knows, and with its users."""

from __future__ import annotations

import json
from pathlib import Path

from argon2 import PasswordHasher
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from invoicepipe.config import ROOT
from invoicepipe.db import Account, Booked, GoodsReceipt, PurchaseOrder, Rules, User, Vendor
from invoicepipe.orders import key

DEMO_PASSWORD = "demo"  # these four people do not exist and the app listens on this computer only
DEMO_USERS = (
    ("cora@quillfennel.example", "Cora Lind", "clerk"),
    ("ravi@quillfennel.example", "Ravi Osei", "reviewer"),
    ("mara@quillfennel.example", "Mara Voss", "manager"),
    ("abel@quillfennel.example", "Abel Quist", "auditor"),
)


def seed(sessions: sessionmaker[Session], data: Path = ROOT / "data") -> None:
    load = lambda name: json.loads((data / name).read_text(encoding="utf-8"))
    with sessions.begin() as session:
        if session.scalar(select(func.count()).select_from(User)):
            return
        hashed = PasswordHasher().hash(DEMO_PASSWORD)
        for email, name, role in DEMO_USERS:
            session.add(User(email=email, name=name, role=role, password_hash=hashed))
        for vendor in load("vendors.json"):
            session.add(Vendor(id=vendor["id"], data=vendor))
        for order in load("purchase_orders.json"):
            session.add(PurchaseOrder(number=order["number"], data=order))
        for receipt in load("goods_receipts.json"):
            session.add(GoodsReceipt(number=receipt["number"], po_number=receipt["po_number"], data=receipt))
        for account in load("accounts.json"):
            session.add(Account(**account))
        for x in load("booked.json"):
            session.add(Booked(vendor_id=x["vendor_id"], item=key(x["description"])[:120], account=x["account"], description=x["description"], uses=x["uses"]))
        session.add(Rules(id=1, data=load("company.json")))
