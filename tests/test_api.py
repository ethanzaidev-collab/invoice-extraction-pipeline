"""Every route with every role, and what a browser is allowed to do."""

from __future__ import annotations

import re

import pytest
from conftest import DATA
from fastapi.testclient import TestClient

from invoicepipe.api import create_app
from invoicepipe.seed import DEMO_USERS

HEADER = {"X-Requested-With": "invoicepipe"}
HERE = "http://127.0.0.1:8230"
ROLES = {role: email for email, _, role in DEMO_USERS}
ALL = {"clerk", "reviewer", "manager", "auditor"}
# Who may use a route. A new route fails the test below until somebody has decided about it.
ALLOWED = {
    ("POST", "/api/invoices"): {"clerk", "reviewer", "manager"},
    ("GET", "/api/invoices"): ALL,
    ("GET", "/api/invoices/{invoice_id}"): ALL,
    ("GET", "/api/invoices/{invoice_id}/pages/{number}"): ALL,
    ("PATCH", "/api/invoices/{invoice_id}"): {"reviewer", "manager"},
    ("POST", "/api/invoices/{invoice_id}/rows"): {"reviewer", "manager"},
    ("POST", "/api/invoices/{invoice_id}/retry"): {"clerk", "reviewer", "manager"},
    ("GET", "/api/results"): ALL,
    ("GET", "/api/figures"): ALL,
    ("POST", "/api/invoices/{invoice_id}/approve"): {"reviewer", "manager"},
    ("POST", "/api/invoices/{invoice_id}/reject"): {"reviewer", "manager"},
    ("POST", "/api/invoices/{invoice_id}/take-back"): {"manager"},
    ("DELETE", "/api/invoices/{invoice_id}"): {"manager"},
    ("POST", "/api/exports/ledger"): {"manager"},
    ("POST", "/api/exports/{target}"): {"manager"},
    ("GET", "/api/exports/files"): {"manager"},
    ("POST", "/api/exports/files/{entry_id}"): {"manager"},
    ("GET", "/api/audit"): {"manager", "auditor"},
}
OPEN_TO_ALL = {("GET", "/api/demo"), ("POST", "/api/session"), ("GET", "/api/session"), ("DELETE", "/api/session")}


@pytest.fixture
def app(settings):
    return create_app(settings, worker=False)


def client(app, role: str | None = None) -> TestClient:
    out = TestClient(app, base_url=HERE, headers=HEADER)
    if role:
        assert out.post("/api/session", json={"email": ROLES[role], "password": "demo"}).status_code == 200
    return out


def routes(app) -> set[tuple[str, str]]:
    return {(method, route.path) for route in app.routes if getattr(route, "methods", None) for method in route.methods if method not in ("HEAD", "OPTIONS")}


def call(c: TestClient, method: str, path: str):
    url = re.sub(r"\{invoice_id\}", "1", path).replace("{number}", "1").replace("{target}", "csv").replace("{entry_id}", "1")
    if (method, path) == ("POST", "/api/invoices"):
        return c.post(url, files={"file": ("a.pdf", (DATA / "samples" / "S-01.pdf").read_bytes())})
    body = {"path": "total", "value": "1.00", "version": 1} if method == "PATCH" else {"note": "a long enough note", "version": 1}
    if path.endswith("/rows"):
        body = {"table": "lines", "version": 1}
    return c.request(method, url, json=None if method in ("GET", "DELETE") else body)


def test_every_route_is_in_the_table(app):
    assert routes(app) == set(ALLOWED) | OPEN_TO_ALL


@pytest.mark.parametrize("role", [None, *sorted(ALL)])
def test_every_role_on_every_route(app, role):
    with_invoice = client(app, "clerk")
    call(with_invoice, "POST", "/api/invoices")
    c = client(app, role)
    for (method, path), allowed in sorted(ALLOWED.items()):
        status = call(c, method, path).status_code
        if role is None:
            assert status == 401, (method, path)
        elif role in allowed:
            assert status not in (401, 403), (role, method, path)
        else:
            assert status == 403, (role, method, path)


def test_requests_from_other_sites_are_refused(app):
    c = client(app, "manager")
    del c.headers["X-Requested-With"]
    for method, path in [*ALLOWED, *OPEN_TO_ALL]:
        if method != "GET":
            assert call(c, method, path).status_code == 403, (method, path)


@pytest.mark.parametrize("name", ["evil.example:8230", "127.0.0.1.evil.example", "", "localhost.evil.example:8230"])
def test_a_site_that_points_its_own_name_here_gets_nothing(app, name):
    """DNS rebinding: to the browser such a page has the same origin, so neither the header nor the cookie rules stop it."""
    for method, path in [*ALLOWED, *OPEN_TO_ALL, ("GET", "/")]:
        assert client(app).request(method, path.replace("{invoice_id}", "1"), headers={"Host": name}).status_code == 400
    assert client(app).get("/api/demo", headers={"Host": "localhost:9000"}).status_code == 200


def test_a_body_without_a_length_is_refused_before_it_is_read(app):
    taken = []

    def endless():
        for _ in range(100):
            taken.append(1)
            yield b"x" * 1024

    answer = client(app).post("/api/invoices", content=endless(), headers={"Content-Type": "multipart/form-data; boundary=x"})
    assert answer.status_code == 411


def test_the_session_cookie_cannot_be_made_up(app):
    c = client(app, "clerk")
    cookie = c.cookies["invoicepipe_session"]
    # Not the last character: some of its bits are padding, and changing only those leaves the signature as it was.
    swapped = lambda place: cookie[:place] + ("A" if cookie[place] != "A" else "B") + cookie[place + 1 :]
    for forged in ("", "x", swapped(2), swapped(-9), cookie.split(".")[0], ROLES["manager"]):
        other = TestClient(app, base_url=HERE, headers=HEADER, cookies={"invoicepipe_session": forged})
        assert other.get("/api/invoices").status_code == 401
    answer = c.post("/api/session", json={"email": ROLES["clerk"], "password": "demo"})
    assert "httponly" in answer.headers["set-cookie"].lower() and "samesite=strict" in answer.headers["set-cookie"].lower()


def test_wrong_passwords(app):
    c = client(app)
    same = {c.post("/api/session", json={"email": e, "password": p}).text for e, p in ((ROLES["manager"], "wrong"), ("nobody@quillfennel.example", "demo"), ("", ""))}
    assert len(same) == 1 and "do not match" in same.pop()


def test_headers_keep_the_page_closed(app):
    policy = client(app).get("/api/demo").headers["content-security-policy"]
    assert "default-src 'none'" in policy and "unsafe" not in policy and "frame-ancestors 'none'" in policy


def test_uploads_are_checked_before_anything_opens_them(app, settings):
    c = client(app, "clerk")
    assert c.post("/api/invoices", files={"file": ("invoice.pdf", b"<script>alert(1)</script>")}).status_code == 415
    assert c.post("/api/invoices", files={"file": ("invoice.pdf", b"%PDF-" + b"0" * (settings.max_file_mb * 1024 * 1024))}).status_code == 413
    assert c.post("/api/invoices").status_code == 422
    assert c.get("/api/invoices").json() == []


def test_pages_cannot_be_used_to_reach_other_files(app):
    c = client(app, "clerk")
    call(c, "POST", "/api/invoices")
    for path in ("0", "2", "..%2Foriginal.pdf", "1/../../secret_key", "-1"):
        assert c.get(f"/api/invoices/1/pages/{path}").status_code in (404, 422)


def test_a_refused_bill_says_why_and_a_lost_file_comes_again(app):
    from invoicepipe.export import LedgerError

    class Refusing:
        def send(self, bill, key):
            raise LedgerError("The ledger cannot take this number.", refused=True)

    service = app.state.service
    manager = client(app, "manager")
    number = manager.post("/api/invoices", files={"file": ("a.pdf", (DATA / "samples" / "S-01.pdf").read_bytes())}).json()["id"]
    assert service.process(number) == "ready"
    first = manager.post("/api/exports/csv")
    listed = manager.get("/api/exports/files").json()
    assert [(f["target"], f["invoices"]) for f in listed] == [("csv", 1)]
    again = manager.post(f"/api/exports/files/{listed[0]['id']}")
    assert again.content == first.content and again.headers["X-Invoice-Count"] == "1" and again.headers["content-type"].startswith("text/csv")
    assert manager.post("/api/exports/files/1").status_code == 404
    assert "CSV file" in manager.get(f"/api/invoices/{number}").json()["held"]

    other = manager.post("/api/invoices", files={"file": ("b.pdf", (DATA / "samples" / "S-02.pdf").read_bytes())}).json()["id"]
    assert service.process(other) == "ready"
    with service.sessions() as session:
        from invoicepipe.db import User
        from invoicepipe.export import send_to_ledger

        boss = session.get(User, ROLES["manager"])
    send_to_ledger(service, boss, Refusing())
    seen = manager.get(f"/api/invoices/{other}").json()
    assert seen["ledger_said"] == "The ledger cannot take this number." and seen["held"] is None
    assert next(row for row in manager.get("/api/invoices").json() if row["id"] == other)["refused"] is True
    taken = manager.post(f"/api/invoices/{other}/take-back", json={"note": "The number is too long", "version": seen["version"]})
    assert taken.status_code == 200
    after = manager.get(f"/api/invoices/{other}").json()
    assert (after["status"], after["ledger_said"], after["held"]) == ("needs_review", None, None)
