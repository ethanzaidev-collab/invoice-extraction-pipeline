"""The web layer: sign-in, uploads, the review screen's data, exports. No rules live here."""

import json
import os
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, FastAPI, File, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel, Field
from sqlalchemy import select
from starlette.middleware.trustedhost import TrustedHostMiddleware

from invoicepipe import audit, figures
from invoicepipe.checks import label
from invoicepipe.config import ROOT, Settings
from invoicepipe.db import Account, Audit, Edit, Export, Invoice, User, connect
from invoicepipe.export import Ledger, earlier_files, export_file, file_again, get_ledger, send_to_ledger
from invoicepipe.extract import choose_provider, get_extractor
from invoicepipe.ground import Extraction
from invoicepipe.seed import DEMO_USERS, seed
from invoicepipe.service import PERMISSIONS, Refused, Service, need, summary

COOKIE = "invoicepipe_session"
SESSION_SECONDS = 12 * 3600
WEB = ROOT / "web" / "dist"
RESULTS = ROOT / "eval" / "results.json"
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' blob:; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
}


class SignIn(BaseModel):
    email: str = Field(max_length=120)
    password: str = Field(max_length=200)


class Correction(BaseModel):
    path: str = Field(max_length=60)
    value: str | None = Field(default=None, max_length=300)
    version: int


class RowChange(BaseModel):
    table: str = Field(max_length=10)
    index: int | None = Field(default=None, ge=0)  # none: add a row at the end
    version: int


class Decision(BaseModel):
    note: str = Field(default="", max_length=500)
    version: int


def _secret(settings: Settings) -> str:
    if value := os.environ.get("SECRET_KEY"):
        return value
    path = settings.storage.parent / "secret_key"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
            handle.write(secrets.token_urlsafe(48))
    return path.read_text()


def create_app(settings: Settings | None = None, ledger: Ledger | None = None, worker: bool = True) -> FastAPI:
    settings = settings or Settings()
    settings.storage.mkdir(parents=True, exist_ok=True)
    sessions = connect(settings.database_url)
    seed(sessions)
    service = Service(sessions, settings, get_extractor(settings))
    ledger = ledger or get_ledger(settings)
    signer = URLSafeTimedSerializer(_secret(settings), salt="session")
    hasher = PasswordHasher()
    unknown_user = hasher.hash(secrets.token_hex(8))
    stop = threading.Event()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        thread = threading.Thread(target=service.work, args=(stop,), daemon=True, name="invoices")
        if worker:
            thread.start()
        yield
        stop.set()
        if worker:
            thread.join(timeout=5)

    app = FastAPI(title="Invoice pipeline", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.service = service

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Another site can make a browser send the cookie, but it cannot add this header.
        if request.method not in ("GET", "HEAD") and request.headers.get("x-requested-with") != "invoicepipe":
            return JSONResponse({"error": "The request did not come from the app."}, 403, HEADERS)
        # Without a length the size is only known when everything has been written to disk, before anyone has asked who is sending.
        if "transfer-encoding" in request.headers:
            return JSONResponse({"error": "The request does not say how long it is."}, 411, HEADERS)
        length = request.headers.get("content-length", "0")
        if not length.isdigit() or int(length) > (settings.max_file_mb + 1) * 1024 * 1024:
            return JSONResponse({"error": f"The file is larger than {settings.max_file_mb} MB."}, 413, HEADERS)
        response = await call_next(request)
        for name, value in HEADERS.items():
            response.headers.setdefault(name, value)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    # A site can point its own name at this computer and then counts as the same origin. It still sends that name.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.allowed_hosts), www_redirect=False)

    @app.exception_handler(Refused)
    async def refused(_: Request, error: Refused):
        return JSONResponse({"error": str(error)}, error.status)

    def current(request: Request) -> User:
        try:
            email = signer.loads(request.cookies.get(COOKIE, ""), max_age=SESSION_SECONDS)
        except BadSignature:
            raise Refused("Please sign in.", 401) from None
        with sessions() as session:
            user = session.get(User, email)
        if user is None:
            raise Refused("Please sign in.", 401)
        return user

    Signed = Annotated[User, Depends(current)]

    def viewer(user: Signed) -> User:
        need(user, "view")
        return user

    Viewer = Annotated[User, Depends(viewer)]

    def me(user: User) -> dict[str, Any]:
        return {"email": user.email, "name": user.name, "role": user.role, "can": sorted(PERMISSIONS.get(user.role, ()))}

    @app.get("/api/demo")
    def demo() -> dict[str, Any]:
        users = [{"email": e, "name": n, "role": r} for e, n, r in DEMO_USERS]
        reader = {"extractor": service.extractor.name, "offline": service.extractor.offline, "plan": choose_provider() == "chatgpt"}
        return {**reader, "masks": sorted(settings.masks), "ledger": settings.ledger, "buyer": settings.buyer_name, "users": users}

    @app.post("/api/session")
    def sign_in(body: SignIn, response: Response) -> dict[str, Any]:
        with sessions() as session:
            user = session.get(User, body.email.strip().lower())
        try:
            hasher.verify(user.password_hash if user else unknown_user, body.password)
        except VerificationError:
            user = None
        if user is None:
            raise Refused("That e-mail address and password do not match.", 401)
        response.set_cookie(COOKIE, signer.dumps(user.email), max_age=SESSION_SECONDS, httponly=True, samesite="strict")
        with sessions.begin() as session:
            audit.write(session, user.email, "signed in")
        return me(user)

    @app.get("/api/session")
    def who(request: Request) -> dict[str, Any] | None:
        try:
            return me(current(request))
        except Refused:
            return None

    @app.delete("/api/session")
    def sign_out(response: Response) -> dict[str, bool]:
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.post("/api/invoices")
    def upload(user: Signed, file: Annotated[UploadFile, File()]) -> dict[str, int]:
        data = file.file.read(settings.max_file_mb * 1024 * 1024 + 1)
        return {"id": service.upload(user, file.filename or "", data)}

    @app.get("/api/invoices")
    def invoices(_: Viewer) -> list[dict[str, Any]]:
        with sessions() as session:
            exported: dict[int, list[str]] = {}
            refused: set[int] = set()
            for item in session.scalars(select(Export).where(Export.state.in_(("done", "refused")))):
                if item.state == "refused":
                    refused.add(item.invoice_id)
                else:
                    exported.setdefault(item.invoice_id, []).append(item.target)
            return [summary(x, exported.get(x.id, []), x.id in refused) for x in session.scalars(select(Invoice).order_by(Invoice.id.desc()).limit(500))]

    @app.get("/api/invoices/{invoice_id}")
    def invoice(invoice_id: int, user: Viewer) -> dict[str, Any]:
        with sessions() as session:
            x = session.get(Invoice, invoice_id)
            if x is None:
                raise Refused("There is no such invoice.", 404)
            edits = session.scalars(select(Edit).where(Edit.invoice_id == invoice_id).order_by(Edit.id))
            names = {u.email: u.name for u in session.scalars(select(User))}
            exports = session.scalars(select(Export).where(Export.invoice_id == invoice_id, Export.state == "done"))
            accepted = x.status in ("ready", "approved")
            said_no = session.scalar(select(Audit).where(Audit.invoice_ref == x.ref, Audit.action == "not taken by the ledger").order_by(Audit.id.desc()).limit(1)) if accepted else None
            stuck = said_no is not None and session.scalar(select(Export.state).where(Export.invoice_id == invoice_id, Export.target == "ledger")) == "refused"
            document = x.document or {"pages": [], "hidden": []}
            family = session.scalars(select(Invoice).where(Invoice.parent_id == invoice_id).order_by(Invoice.id))
            decidable = x.extraction is not None and "approve" in PERMISSIONS.get(user.role, ())
            return {
                **summary(x, []), "version": x.version, "uploaded_by": names.get(x.uploaded_by, x.uploaded_by), "extractor": x.extractor, "usage": x.usage,
                "decided_by": names.get(x.decided_by or "", x.decided_by), "decided_at": x.decided_at, "decision_note": x.decision_note,
                "pages": document["pages"], "hidden": document["hidden"], "extraction": x.extraction, "checks": x.checks or [],
                "titles": {c["code"]: figures.title(c["code"]) for c in x.checks or [] if not c["ok"]},
                "labels": {path: label(path) for path, _ in Extraction.from_json(x.extraction).all()} if x.extraction else {},
                "coding": x.coding or [], "accounts": [{"number": a.number, "name": a.name} for a in session.scalars(select(Account).order_by(Account.number))],
                "matching": x.matching, "po_number": x.po_number,
                "parent": {"id": x.parent_id, "ref": f"R-{x.parent_id:04d}"} if x.parent_id else None, "parts": [summary(p, []) for p in family],
                "obstacle": service.obstacle(session, user, x) if decidable else None, "needs_reason": bool(service.needs_reason(x)),
                "edits": [{"at": e.at, "user": names.get(e.user, e.user), "field": label(e.path), "old": e.old, "new": e.new} for e in edits],
                "exports": [{"target": e.target, "at": e.at, "remote_id": e.remote_id} for e in exports],
                # Why the ledger did not take it, and why it cannot be opened again. Each is None when it does not apply.
                "ledger_said": said_no.detail.get("reason") if stuck else None, "held": service.held_by(session, x) if accepted else None,
            }

    @app.get("/api/invoices/{invoice_id}/pages/{number}")
    def page(invoice_id: int, number: int, _: Viewer) -> FileResponse:
        path: Path = service.folder(invoice_id) / f"page-{number}.jpg"
        if not path.is_file():
            raise Refused("There is no such page.", 404)
        return FileResponse(path, media_type="image/jpeg")

    @app.patch("/api/invoices/{invoice_id}")
    def correct(invoice_id: int, body: Correction, user: Signed) -> dict[str, bool]:
        service.correct(user, invoice_id, body.path, body.value, body.version)
        return {"ok": True}

    @app.post("/api/invoices/{invoice_id}/rows")
    def change_rows(invoice_id: int, body: RowChange, user: Signed) -> dict[str, bool]:
        service.change_rows(user, invoice_id, body.table, body.index, body.version)
        return {"ok": True}

    @app.post("/api/invoices/{invoice_id}/retry")
    def retry(invoice_id: int, user: Signed) -> dict[str, bool]:
        service.retry(user, invoice_id)
        return {"ok": True}

    @app.post("/api/invoices/{invoice_id}/approve")
    def approve(invoice_id: int, body: Decision, user: Signed) -> dict[str, bool]:
        service.approve(user, invoice_id, body.note, body.version)
        return {"ok": True}

    @app.post("/api/invoices/{invoice_id}/reject")
    def reject(invoice_id: int, body: Decision, user: Signed) -> dict[str, bool]:
        service.reject(user, invoice_id, body.note, body.version)
        return {"ok": True}

    @app.post("/api/invoices/{invoice_id}/take-back")
    def take_back(invoice_id: int, body: Decision, user: Signed) -> dict[str, bool]:
        service.take_back(user, invoice_id, body.note, body.version)
        return {"ok": True}

    @app.delete("/api/invoices/{invoice_id}")
    def erase(invoice_id: int, user: Signed) -> dict[str, bool]:
        service.erase(user, invoice_id)
        return {"ok": True}

    @app.post("/api/exports/ledger")
    def ledger_export(user: Signed) -> dict[str, Any]:
        return send_to_ledger(service, user, ledger)

    def as_file(content: str, count: int, target: str) -> Response:
        media = "text/csv; charset=utf-8" if target == "csv" else "application/json"
        return Response(content, media_type=media, headers={"X-Invoice-Count": str(count), "Content-Disposition": f'attachment; filename="invoices.{target}"'})

    @app.get("/api/exports/files")
    def files(user: Signed) -> list[dict[str, Any]]:
        return earlier_files(service, user)

    @app.post("/api/exports/files/{entry_id}")
    def file_once_more(entry_id: int, user: Signed) -> Response:
        return as_file(*file_again(service, user, entry_id))

    @app.post("/api/exports/{target}")
    def file_export(target: str, user: Signed) -> Response:
        return as_file(*export_file(service, user, target), target)

    @app.get("/api/audit")
    def log(user: Signed) -> dict[str, Any]:
        need(user, "audit")
        with sessions() as session:
            entries = session.scalars(select(Audit).order_by(Audit.id.desc()).limit(300))
            told = lambda e: {"invoice": e.invoice_ref, "result": e.detail.get("result"), "says": figures.told(e.action, e.detail)}
            return {"problem": audit.verify(session), "entries": [{"id": e.id, "at": e.at, "user": e.user, "action": e.action, **told(e)} for e in entries]}

    @app.get("/api/figures")
    def how_it_goes(_: Viewer) -> dict[str, Any]:
        with sessions() as session:
            return figures.collect(session)

    @app.get("/api/results")
    def results(_: Viewer) -> dict[str, Any] | None:
        """The saved accuracy measurements, or nothing when there are none yet."""
        return json.loads(RESULTS.read_text(encoding="utf-8")) if RESULTS.is_file() else None

    if WEB.is_dir():
        app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app
