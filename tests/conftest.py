from __future__ import annotations

import copy
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from invoicepipe.checks import Books, Past  # noqa: E402
from invoicepipe.config import Settings  # noqa: E402
from invoicepipe.extract import Extracted  # noqa: E402
from invoicepipe.ground import FIELDS, LINE_FIELDS, TAX_FIELDS, Extraction, Value  # noqa: E402
from invoicepipe.words import Document  # noqa: E402

# Tests never reach a provider, whatever keys the person running them has.
for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "LLM_MODEL", "LLM_EFFORT", "MASK_BEFORE_SENDING", "LEDGER", "BUYER_NAME", "AS_OF_DATE", "DATABASE_URL"):
    os.environ.pop(name, None)
os.environ["LLM_PROVIDER"] = "offline"
os.environ["CHATGPT_HOME"] = str(ROOT / "tests" / "nobody-is-signed-in")  # the person running them may be

DATA = ROOT / "data"
TODAY = "2026-12-22"


def load(name: str):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


@dataclass
class World:
    vendors: list[dict]
    orders: dict[str, dict]
    receipts: list[dict]
    rules: dict

    def vendor(self, key: str) -> dict:
        return next(v for v in self.vendors if v["id"] == key)

    def books(self, past: list[Past] | tuple = ()) -> Books:
        return Books(self.orders, self.receipts, list(past), self.rules)


@pytest.fixture(scope="session")
def world() -> World:
    return World(load("vendors.json"), {o["number"]: o for o in load("purchase_orders.json")}, load("goods_receipts.json"), load("company.json"))


@pytest.fixture(scope="session")
def dev() -> list[dict]:
    return load("truth/dev.json")


@pytest.fixture(scope="session")
def samples() -> dict[str, dict]:
    return {t["id"]: t for t in load("truth/sample.json")}


@pytest.fixture(scope="session")
def other_samples() -> dict[str, dict]:
    return {t["id"]: t for t in load("truth/sample_other.json")}


@pytest.fixture
def settings(tmp_path) -> Settings:
    """A fresh database per test: SQLite, or PostgreSQL when TEST_DATABASE_URL is set."""
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        from sqlalchemy import create_engine

        from invoicepipe.db import Base

        engine = create_engine(url)
        Base.metadata.drop_all(engine)
        engine.dispose()
    return Settings(database_url=url or f"sqlite:///{tmp_path / 'test.db'}", storage=tmp_path / "files", as_of=TODAY)


def from_truth(record: dict) -> Extraction:
    """A perfect extraction, so the checks can be tested without reading a file."""
    count = 0

    def value(kind: str, item: dict) -> Value:
        nonlocal count
        count += 1
        if item["value"] is None:
            return Value(kind)
        text = item["value"]
        return Value(kind, f"{float(text):.2f}" if kind == "money" else text, text, [count], [], "confirmed")

    out = Extraction(record["doc_type"])
    out.fields = {name: value(kind, record["fields"].get(name, {"value": None})) for name, kind in FIELDS.items()}
    out.lines = [{name: value(kind, line[name]) for name, kind in LINE_FIELDS.items()} for line in record["lines"]]
    out.taxes = [{name: value(kind, tax[name]) for name, kind in TAX_FIELDS.items()} for tax in record["taxes"]]
    return out


@pytest.fixture
def empty_document() -> Document:
    return Document()


@pytest.fixture(scope="session")
def readings(samples):
    """A few samples, read once: id -> (document, answer of the offline extractor)."""
    from invoicepipe.extract.offline import OfflineExtractor
    from invoicepipe.reader import Limits, read

    extractor = OfflineExtractor("Quillfennel Interiors Inc.")
    out = {}
    for key in ("S-01", "S-02", "S-04", "S-05", "S-07", "S-08", "S-09", "S-10", "S-18", "S-19"):
        doc = read((DATA / "samples" / samples[key]["file"]).read_bytes(), Limits())
        out[key] = (doc.to_json(), extractor.extract(doc).answer)
    return out


@pytest.fixture
def service(settings):
    from invoicepipe.db import connect
    from invoicepipe.extract.offline import OfflineExtractor
    from invoicepipe.seed import seed
    from invoicepipe.service import Service

    settings.storage.mkdir(parents=True)
    sessions = connect(settings.database_url)
    seed(sessions)
    return Service(sessions, settings, OfflineExtractor(settings.buyer_name))


@pytest.fixture
def people(service):
    from sqlalchemy import select

    from invoicepipe.db import User

    with service.sessions() as session:
        return {u.role: u for u in session.scalars(select(User))}


@pytest.fixture
def receive(service, people, samples, readings):
    """Put a sample into the system as if it had just been uploaded and read."""

    def put(key: str, salt: bytes = b"") -> tuple[int, str]:
        data = (DATA / "samples" / samples[key]["file"]).read_bytes() + salt
        number = service.upload(people["clerk"], samples[key]["file"], data)
        doc, answer = readings[key]
        return number, service.decide(number, (Document.from_json(copy.deepcopy(doc)), Extracted(copy.deepcopy(answer))))

    return put
