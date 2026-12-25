"""A small stand-in for an accounting system, so the demo never talks to a real one.

It keeps bills in memory, honours the ``Idempotency-Key`` header and shows what it holds.
"""

from __future__ import annotations

import threading
from html import escape
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware


def accounts(bill: dict[str, Any]) -> str:
    return ", ".join(sorted({str(line.get("account")) for line in bill.get("lines") or [] if isinstance(line, dict) and line.get("account")}))


def create_app() -> FastAPI:
    app = FastAPI(title="Demo ledger", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"], www_redirect=False)
    bills: dict[str, dict[str, Any]] = {}
    lock = threading.Lock()

    @app.post("/api/bills")
    def add(bill: dict[str, Any], idempotency_key: str | None = Header(default=None)) -> JSONResponse:
        if not idempotency_key:
            raise HTTPException(400, "Idempotency-Key is required.")
        with lock:
            if idempotency_key in bills:
                return JSONResponse(bills[idempotency_key], 200)
            stored = {"id": f"BILL-{len(bills) + 1:05d}", **bill}
            bills[idempotency_key] = stored
            return JSONResponse(stored, 201)

    @app.get("/api/bills")
    def listing() -> list[dict[str, Any]]:
        return list(bills.values())

    @app.get("/", response_class=HTMLResponse)
    def page() -> str:
        rows = "".join("<tr>" + "".join(f"<td>{escape(str(b.get(k) or ''))}</td>" for k in ("id", "vendor_name", "invoice_number", "issue_date", "currency", "total")) + f"<td>{escape(accounts(b))}</td></tr>" for b in bills.values())
        return f"<!doctype html><meta charset=utf-8><title>Demo ledger</title><style>body{{font:15px system-ui;margin:40px}}td,th{{padding:6px 14px;text-align:left;border-bottom:1px solid #ddd}}</style><h1>Demo ledger</h1><p>{len(bills)} bills. Stand-in for an accounting system, kept in memory.</p><table><tr><th>Bill<th>Vendor<th>Number<th>Date<th>Currency<th>Total<th>Accounts</tr>{rows}</table>"

    return app


app = create_app()
