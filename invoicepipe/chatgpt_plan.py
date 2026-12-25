"""Signing in with ChatGPT, so that one person can read invoices on their own ChatGPT plan.

    python -m invoicepipe chatgpt login     opens the browser; you approve there
    python -m invoicepipe chatgpt status | models | logout

This is OpenAI's documented route for open-source apps that run on the user's own computer:
https://developers.openai.com/siwc/token-sharing-open-source. There is no API key and no client
secret. The first sign-in registers this installation with your account, and requests go to the
public Responses API with a token that lasts an hour. Under OpenAI's terms a sign-in serves only
the person who signed in. A server that other people use needs an API key.

The sign-in is kept in .chatgpt/ next to .env, readable by its owner only. Treat it like a password.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import secrets
import time
import urllib.parse
import uuid
import webbrowser
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import httpx

from invoicepipe.config import ROOT

try:
    import fcntl
except ImportError:  # Windows has no such lock
    fcntl = None  # type: ignore[assignment]

APP = "Invoice Extraction Pipeline"
ISSUER = "https://auth.openai.com"
AUTHORIZE = f"{ISSUER}/api/accounts/authorize"
TOKEN = f"{ISSUER}/api/accounts/oauth/token"
DISCOVERY = f"{ISSUER}/.well-known/openid-configuration"
API = "https://api.openai.com/v1"  # also what a token is good for
PLAN = "chatgpt.tokens.use.direct"
SCOPES = f"openid profile email offline_access resource.invoke {PLAN}"
NEWCOMER = "dynamic_agent_client"  # stands for a client that has no number yet
PORTS = range(8234, 8240)
CALLBACK = "/auth/callback"
SIGNING = {"RS256", "RS384", "RS512", "PS256", "ES256", "ES384"}  # never "none", never a shared secret
GONE = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired", "refresh_token_invalidated", "refresh_token_reused"}
USAGE = "https://chatgpt.com/settings/usage"
LOGIN = "Run: python -m invoicepipe chatgpt login"


class PlanError(Exception):
    """The message is shown to the user, so it holds no token and nothing of the service's own answer."""


class Plan:
    def __init__(self, folder: Path | str | None = None, http: httpx.Client | None = None):
        self.folder = Path(folder or os.environ.get("CHATGPT_HOME") or ROOT / ".chatgpt")
        self.path = self.folder / "login.json"
        self.http = http or httpx.Client(timeout=30)

    # The file

    def load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def save(self, data: dict[str, Any]) -> None:
        """All at once and for the owner only. A half-written file would lose the sign-in."""
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        draft = self.folder / f".{secrets.token_hex(6)}.tmp"
        try:
            with os.fdopen(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
                json.dump(data, out, indent=1)
                out.flush()
                os.fsync(out.fileno())
            os.replace(draft, self.path)
        finally:
            draft.unlink(missing_ok=True)

    @contextlib.contextmanager
    def lock(self) -> Iterator[None]:
        """One renewal at a time. Each renewal replaces the token that the next one needs."""
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(self.folder / ".lock", "a", encoding="utf-8") as handle:
            if fcntl is not None:
                fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    # Signing in and out

    def login(self, open_browser: Callable[[str], Any] = webbrowser.open, say: Callable[[str], Any] = print, wait: float = 600, new: bool = False) -> dict[str, Any]:
        """Sign in through the browser. Nothing is saved unless everything about the answer checks out."""
        record = self.load()
        host = record.get("host") or f"urn:uuid:{uuid.uuid4()}"  # names this installation, and nobody
        known = None if new else (record.get("account") or {}).get("client_id")
        state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        server = _listen()
        back = f"http://127.0.0.1:{server.server_address[1]}{CALLBACK}"
        query = {"client_id": known or NEWCOMER, "response_type": "code", "redirect_uri": back, "scope": SCOPES, "resource": API, "ext_agent_host_id": host,
                 "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256"}
        if not known:
            query["agent_name_hint"] = APP
        elif hint := (record.get("tokens") or {}).get("id_token"):
            query["id_token_hint"] = hint  # says which account is meant, proves nothing
        url = f"{AUTHORIZE}?{urllib.parse.urlencode(query)}"
        try:
            say(f"{APP} receives your ChatGPT name, e-mail address and account id, and keeps them with the sign-in in {self.path}.")
            say(f"Continue with ChatGPT in the browser. If no page opens, open this one:\n\n{url}\n")
            with contextlib.suppress(Exception):
                open_browser(url)
            answer = _wait_for_answer(server, wait)
        finally:
            server.server_close()

        if answer is None:
            raise PlanError(f"No answer came from the browser in time. {LOGIN}")
        if not secrets.compare_digest(answer.get("state", "").encode(), state.encode()):
            raise PlanError("The answer from the browser does not belong to this sign-in. Nothing was saved.")
        if "error" in answer:
            raise PlanError("The sign-in was declined in the browser." if answer["error"] == "access_denied" else "The sign-in failed in the browser. Nothing was saved.")
        client = answer.get("client_id") or known
        if not answer.get("code") or not client or client == NEWCOMER or (known and client != known):
            raise PlanError("The sign-in did not complete, or was made for another registration. Nothing was saved.")

        status, body = self._send("POST", TOKEN, data={"grant_type": "authorization_code", "client_id": client, "code": answer["code"], "code_verifier": verifier, "redirect_uri": back, "resource": API})
        if status != 200 or not body.get("access_token") or not body.get("id_token"):
            raise PlanError(f"The sign-in could not be completed (HTTP {status}). {LOGIN}")
        who = self._verified(body["id_token"], client, nonce)
        tokens = _tokens(body, {"id_token": body["id_token"]})
        self.save({"host": host, "account": {"client_id": client, "sub": who["sub"], "email": who.get("email")}, "tokens": tokens})
        return {"email": who.get("email"), "plan": PLAN in tokens["scopes"] and bool(tokens.get("refresh_token"))}

    def _verified(self, id_token: str, client: str, nonce: str) -> dict[str, Any]:
        """Who signed in, once signature, issuer, audience, expiry and the number of this attempt are right."""
        import jwt

        status, about = self._send("GET", DISCOVERY)
        if status != 200 or about.get("issuer") != ISSUER or not str(about.get("jwks_uri", "")).startswith("https://"):
            raise PlanError("OpenAI's signing keys could not be read, so the sign-in was not accepted.")
        status, keys = self._send("GET", about["jwks_uri"])
        try:
            name = jwt.get_unverified_header(id_token).get("kid")
            key = next(k for k in keys.get("keys", []) if k.get("kid") == name)
            allowed = sorted(SIGNING & set(about.get("id_token_signing_alg_values_supported") or ["RS256"]))
            claims = jwt.decode(id_token, jwt.PyJWK(key).key, algorithms=allowed, audience=client, issuer=ISSUER, options={"require": ["exp", "iat", "sub"]})
        except (jwt.PyJWTError, StopIteration, ValueError, TypeError) as error:
            raise PlanError("The identity that came with the sign-in could not be verified. Nothing was saved.") from error
        if claims.get("nonce") != nonce:
            raise PlanError("The identity does not belong to this sign-in. Nothing was saved.")
        return claims

    def logout(self) -> bool:
        """Withdraw the sign-in and forget the tokens. True when OpenAI confirmed it. The registration stays for the next time."""
        with self.lock():
            record = self.load()
            tokens, account = record.pop("tokens", None) or {}, record.get("account") or {}
            confirmed = False
            if tokens.get("refresh_token"):
                with contextlib.suppress(PlanError):
                    where = self._send("GET", DISCOVERY)[1].get("revocation_endpoint", "")
                    if where.startswith("https://"):
                        confirmed = self._send("POST", where, data={"token": tokens["refresh_token"], "token_type_hint": "refresh_token", "client_id": account.get("client_id", "")})[0] == 200
            self.save(record)
        return confirmed

    # Using it

    def ready(self) -> bool:
        tokens = self.load().get("tokens") or {}
        return bool(tokens.get("refresh_token")) and PLAN in tokens.get("scopes", [])

    def token(self, renew: bool = False) -> str:
        """A token that is still good for a while. It is renewed five minutes before it ends, or on request."""
        with self.lock():
            record = self.load()
            tokens, now = record.get("tokens") or {}, time.time()
            if not tokens.get("refresh_token") or PLAN not in tokens.get("scopes", []):
                raise PlanError(f"Nobody is signed in with ChatGPT, or the use of the plan was not allowed. {LOGIN}")
            if now < tokens["expires_at"] and ((now < tokens["expires_at"] - 300 and not renew) or now < (tokens.get("earliest_refresh_at") or 0)):
                return tokens["access_token"]
            status, body = self._send("POST", TOKEN, data={"grant_type": "refresh_token", "client_id": record["account"]["client_id"], "refresh_token": tokens["refresh_token"], "resource": API})
            if status == 200 and body.get("access_token"):
                record["tokens"] = _tokens(body, tokens)
                self.save(record)  # before anything else: the old one is used up
                return body["access_token"]
            if _code(body) in GONE:
                record.pop("tokens")
                self.save(record)
                raise PlanError(f"The ChatGPT sign-in has ended. {LOGIN}")
            raise PlanError("The ChatGPT sign-in could not be renewed just now. Try again.")

    def models(self) -> list[str]:
        """What this account may use on its plan."""
        status, body = self._send("GET", f"{API}/models", headers={"Authorization": f"Bearer {self.token()}"})
        if status != 200:
            raise PlanError(f"The list of models could not be read (HTTP {status}).")
        return [x["slug"] for x in body.get("models") or [] if isinstance(x, dict) and x.get("visibility") == "list" and x.get("slug")]

    def _send(self, method: str, url: str, **options: Any) -> tuple[int, dict[str, Any]]:
        try:
            response = self.http.request(method, url, **options)
            body = response.json() if response.content else {}
        except httpx.HTTPError as error:
            raise PlanError("OpenAI could not be reached. Check the connection and try again.") from error
        except ValueError:
            body = {}
        return response.status_code, body if isinstance(body, dict) else {}


def _tokens(body: dict[str, Any], old: dict[str, Any]) -> dict[str, Any]:
    return {**old, "access_token": body["access_token"], "refresh_token": body.get("refresh_token") or old.get("refresh_token"), "id_token": body.get("id_token") or old["id_token"],
            "expires_at": time.time() + float(body.get("expires_in") or 3600), "earliest_refresh_at": body.get("earliest_refresh_at"),
            "scopes": sorted(str(body["scope"]).split()) if body.get("scope") else old.get("scopes", [])}


def _code(body: dict[str, Any]) -> str:
    error = body.get("error")
    return str(error.get("code") or error.get("type") or "") if isinstance(error, dict) else str(error or "")


class _Callback(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        target = urllib.parse.urlsplit(self.path)
        if target.path != CALLBACK:
            self.send_error(404)
            return
        self.server.answer = {k: v[0] for k, v in urllib.parse.parse_qs(target.query).items()}  # type: ignore[attr-defined]
        self.send_response(200)
        for name, value in (("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer")):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(f"<p style='font:16px sans-serif;margin:3em'>{APP}: you can close this page and go back to the terminal.</p>".encode())

    def log_message(self, *_: Any) -> None:
        """The address holds a code that works once. It stays out of the terminal."""


def _listen() -> HTTPServer:
    for port in PORTS:
        with contextlib.suppress(OSError):
            server = HTTPServer(("127.0.0.1", port), _Callback)
            server.answer = None  # type: ignore[attr-defined]
            return server
    raise PlanError(f"The sign-in needs a free port between {PORTS.start} and {PORTS.stop - 1}.")


def _wait_for_answer(server: HTTPServer, wait: float) -> dict[str, str] | None:
    end = time.monotonic() + wait
    while server.answer is None and (left := end - time.monotonic()) > 0:  # type: ignore[attr-defined]
        server.timeout = min(1.0, left)
        server.handle_request()
    return server.answer  # type: ignore[attr-defined]


def command(what: str, new: bool = False) -> int:
    """python -m invoicepipe chatgpt ..."""
    plan = Plan()
    try:
        if what == "login":
            found = plan.login(say=lambda text: print(text, flush=True), new=new)
            print(f"Signed in as {found['email'] or 'your ChatGPT account'}.")
            if not found["plan"]:
                print("The use of your ChatGPT plan was not allowed, so no invoice can be read with it. Sign in again and allow it, or use an API key.")
                return 1
            print(f"You're using your ChatGPT plan: every invoice the app reads counts against it. Manage usage: {USAGE}")
            print("Set LLM_PROVIDER=chatgpt and start the app.")
        elif what == "status":
            who = (plan.load().get("account") or {}).get("email") or "your ChatGPT account"
            print(f"Signed in as {who}, and the plan may be used." if plan.ready() else f"Not signed in. {LOGIN}")
            return 0 if plan.ready() else 1
        elif what == "models":
            print("\n".join(plan.models()))
        else:
            print("Signed out." if plan.logout() else "Signed out here. OpenAI did not confirm it, so check the connected apps in your ChatGPT settings.")
    except PlanError as error:
        print(error)
        return 1
    return 0
