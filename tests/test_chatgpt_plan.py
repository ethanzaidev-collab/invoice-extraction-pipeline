"""Signing in with ChatGPT and reading invoices on the person's own plan.

A stand-in written after OpenAI's published pages answers for their services. The tests hold this
client to those pages. They cannot show that the real service does the same.
"""

from __future__ import annotations

import base64
import hashlib
import json
import stat
import threading
import time
import urllib.parse
import urllib.request

import httpx
import httpx2
import jwt
import pytest
from conftest import ROOT
from cryptography.hazmat.primitives.asymmetric import rsa

from invoicepipe import chatgpt_plan as cp
from invoicepipe.config import Settings
from invoicepipe.extract import ExtractorError, choose_provider, get_extractor
from invoicepipe.extract.llm import ChatGPTPlanExtractor
from invoicepipe.extract.prompt import SCHEMA, render
from invoicepipe.words import Document

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
CLIENT = "oaiapp_123"


class Service:
    """Enough of OpenAI's sign-in and Responses API, with switches for what can go wrong."""

    def __init__(self) -> None:
        self.asked: list[dict] = []
        self.forms: list[dict] = []
        self.requests: list[tuple[str, dict]] = []
        self.back: dict = {}  # changes to what the browser brings back
        self.claims: dict = {}
        self.key, self.scope, self.refusal, self.serial, self.case = KEY, cp.SCOPES, "", 0, "ok"
        self.text = "{}"

    def browser(self, url: str) -> None:
        self.query = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).items()}
        self.asked.append(self.query)
        answer = {"code": "code-1", "state": self.query["state"], **({"client_id": CLIENT} if self.query["client_id"] == cp.NEWCOMER else {}), **self.back}
        where = f"{self.query['redirect_uri']}?{urllib.parse.urlencode({k: v for k, v in answer.items() if v is not None})}"
        threading.Thread(target=lambda: urllib.request.urlopen(where, timeout=10).read(), daemon=True).start()

    def tokens(self) -> dict:
        self.serial += 1
        self.access, self.refresh = f"secret-access-{self.serial}", f"secret-refresh-{self.serial}"
        return {"access_token": self.access, "refresh_token": self.refresh, "expires_in": 3600, "scope": self.scope}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url, form = str(request.url), {k: v[0] for k, v in urllib.parse.parse_qs(request.content.decode()).items()}
        if url == cp.DISCOVERY:
            return httpx.Response(200, json={"issuer": cp.ISSUER, "jwks_uri": f"{cp.ISSUER}/jwks", "revocation_endpoint": f"{cp.ISSUER}/revoke", "id_token_signing_alg_values_supported": ["RS256"]})
        if url == f"{cp.ISSUER}/jwks":
            return httpx.Response(200, json={"keys": [{**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key())), "kid": "k1"}]})
        if url == f"{cp.API}/models":
            return httpx.Response(200, json={"models": [{"slug": "inner", "visibility": "hide"}, {"slug": "gpt-6.2-sol", "visibility": "list"}]})
        self.forms.append({"url": url, **form})
        if url == f"{cp.ISSUER}/revoke":
            return httpx.Response(200)
        assert url == cp.TOKEN and form["resource"] == cp.API
        if form["grant_type"] == "refresh_token":
            if self.refusal or form["refresh_token"] != self.refresh:
                return httpx.Response(400, json={"error": self.refusal or "refresh_token_reused"})
            return httpx.Response(200, json=self.tokens())
        proof = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
        assert proof == self.query["code_challenge"] and form["redirect_uri"] == self.query["redirect_uri"] and form["client_id"] == CLIENT
        claims = {"iss": cp.ISSUER, "aud": CLIENT, "sub": "s1", "email": "ethan@example.com", "nonce": self.query["nonce"], "iat": int(time.time()), "exp": int(time.time()) + 600, **self.claims}
        signed = jwt.encode(claims, self.key, algorithm="RS256" if self.key else "none", headers={"kid": "k1"})
        return httpx.Response(200, json={**self.tokens(), "id_token": signed})

    def respond(self, request: httpx2.Request) -> httpx2.Response:
        """The Responses API as a plan may use it."""
        body, count = json.loads(request.content), len(self.requests) + 1
        self.requests.append((request.headers["authorization"], body))
        if self.case == "offline":
            raise httpx2.ConnectError("no route", request=request)
        if request.headers["authorization"] != f"Bearer {self.access}" or self.case == "401" or (self.case == "401 once" and count == 1):
            return httpx2.Response(401, json={"error": {"code": "invalid_api_key", "message": "secret"}})
        if self.case == "limit first":
            return httpx2.Response(429, json={"error": {"code": "subscription_sharing_usage_limit_exceeded", "message": "secret"}})
        if isinstance(self.case, int):
            return httpx2.Response(self.case, json={"error": {"code": "x", "message": "secret"}})
        whole = {"id": "r", "object": "response", "created_at": 1, "model": body["model"], "status": "completed", "output": [], "parallel_tool_calls": False, "tool_choice": "auto", "tools": []}
        used = {"input_tokens": 1200, "output_tokens": 900, "total_tokens": 2100, "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}
        half = len(self.text) // 2
        place = {"item_id": "m", "output_index": 0, "content_index": 0}
        events = [{"type": "response.output_text.delta", "delta": part, "logprobs": [], **place} for part in (self.text[:half], self.text[half:])]
        end = {
            "ok": {"type": "response.completed", "response": {**whole, "usage": used}}, "401 once": {"type": "response.completed", "response": {**whole, "usage": used}},
            "limit later": {"type": "response.failed", "response": {**whole, "status": "failed", "error": {"code": "subscription_sharing_usage_limit_exceeded", "message": "secret"}}},
            "failed": {"type": "response.failed", "response": {**whole, "status": "failed", "error": {"code": "server_error", "message": "secret"}}},
            "incomplete": {"type": "response.incomplete", "response": {**whole, "status": "incomplete"}},
            "refused": {"type": "response.refusal.done", "refusal": "no", **place},
        }.get(str(self.case))
        events += [end] if end else []
        return httpx2.Response(200, content="".join(f"event: {e['type']}\ndata: {json.dumps({**e, 'sequence_number': i})}\n\n" for i, e in enumerate(events)).encode(), headers={"content-type": "text/event-stream"})


@pytest.fixture
def openai():
    return Service()


@pytest.fixture
def plan(openai, tmp_path, monkeypatch):
    monkeypatch.setenv("CHATGPT_HOME", str(tmp_path / "home"))
    return cp.Plan(http=httpx.Client(transport=httpx.MockTransport(openai)))


def sign_in(openai, plan, **options):
    return plan.login(open_browser=openai.browser, say=lambda _: None, wait=10, **options)


def connect(openai, plan, **options) -> ChatGPTPlanExtractor:
    out = ChatGPTPlanExtractor(Settings(**options), http_client=httpx2.Client(transport=httpx2.MockTransport(openai.respond)))
    out.plan = plan
    return out


def age(plan, seconds: float) -> None:
    record = plan.load()
    record["tokens"]["expires_at"] = time.time() + seconds
    plan.save(record)


# Signing in


def test_a_sign_in_registers_this_installation_and_is_kept_for_its_owner_only(openai, plan):
    assert sign_in(openai, plan) == {"email": "ethan@example.com", "plan": True}
    asked = openai.asked[0]
    assert asked["client_id"] == "dynamic_agent_client" and asked["agent_name_hint"] == "Invoice Extraction Pipeline" and asked["resource"] == "https://api.openai.com/v1"
    assert asked["scope"] == "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct" and asked["code_challenge_method"] == "S256"
    back = urllib.parse.urlsplit(asked["redirect_uri"])
    assert (back.scheme, back.hostname, back.path) == ("http", "127.0.0.1", "/auth/callback") and back.port in cp.PORTS
    assert stat.S_IMODE(plan.path.stat().st_mode) == 0o600 and stat.S_IMODE(plan.folder.stat().st_mode) == 0o700
    assert plan.ready() and not list(plan.folder.glob("*.tmp")) and not list(plan.folder.glob(".*.tmp"))
    sign_in(openai, plan)
    again = openai.asked[1]
    assert again["client_id"] == CLIENT and "agent_name_hint" not in again and again["ext_agent_host_id"] == asked["ext_agent_host_id"]
    assert all(again[x] != asked[x] for x in ("state", "nonce", "code_challenge"))


@pytest.mark.parametrize(("back", "claims", "key", "says"), [
    ({"state": "of-somebody-else"}, {}, KEY, "does not belong"), ({"state": "\u00e9"}, {}, KEY, "does not belong"), ({"error": "access_denied", "code": None}, {}, KEY, "declined"),
    ({"error": "server_error"}, {}, KEY, "failed"), ({"client_id": None}, {}, KEY, "did not complete"), ({"code": None}, {}, KEY, "did not complete"),
    ({}, {"nonce": "another"}, KEY, "does not belong"), ({}, {"aud": "another"}, KEY, "verified"), ({}, {"iss": "https://evil.example"}, KEY, "verified"), ({}, {"exp": 1}, KEY, "verified"),
    ({}, {}, OTHER, "verified"), ({}, {}, None, "verified"),
])  # fmt: skip
def test_a_sign_in_that_does_not_check_out_saves_nothing(openai, plan, back, claims, key, says):
    openai.back, openai.claims, openai.key = back, claims, key
    with pytest.raises(cp.PlanError, match=says):
        sign_in(openai, plan)
    assert plan.load() == {} and not plan.ready()


def test_an_answer_for_another_registration_changes_nothing(openai, plan):
    sign_in(openai, plan)
    before = plan.load()
    openai.back = {"client_id": "oaiapp_other"}
    with pytest.raises(cp.PlanError, match="another registration"):
        sign_in(openai, plan)
    assert plan.load() == before


def test_nobody_answers(plan):
    with pytest.raises(cp.PlanError, match="in time"):
        plan.login(open_browser=lambda _: None, say=lambda _: None, wait=0.2)


def test_without_the_consent_for_the_plan_the_app_does_not_start(openai, plan):
    openai.scope = "openid email offline_access"
    assert sign_in(openai, plan)["plan"] is False
    with pytest.raises(cp.PlanError, match="not allowed"):
        plan.token()
    with pytest.raises(SystemExit, match="nobody is signed in"):
        connect(openai, plan)


def test_signing_out_withdraws_the_sign_in(openai, plan):
    sign_in(openai, plan)
    token = plan.load()["tokens"]["refresh_token"]
    assert plan.logout() is True and openai.forms[-1]["token"] == token
    assert "tokens" not in plan.load() and plan.load()["account"]["client_id"] == CLIENT
    assert plan.logout() is False


# Tokens


def test_a_token_is_renewed_once_and_its_successor_is_kept(openai, plan):
    sign_in(openai, plan)
    first = plan.token()
    assert plan.token() == first
    age(plan, 60)
    found, threads = [], [threading.Thread(target=lambda: found.append(plan.token())) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert set(found) == {openai.access} and openai.access != first and openai.serial == 2
    assert plan.load()["tokens"]["refresh_token"] == openai.refresh and plan.load()["tokens"]["id_token"]


@pytest.mark.parametrize(("refusal", "stays"), [("refresh_token_reused", False), ("invalid_grant", False), ("temporarily_unavailable", True)])
def test_a_refused_renewal_ends_the_sign_in_only_when_it_is_final(openai, plan, refusal, stays):
    sign_in(openai, plan)
    age(plan, -10)
    openai.refusal = refusal
    with pytest.raises(cp.PlanError, match="renewed just now" if stays else "has ended"):
        plan.token()
    assert plan.ready() is stays


# Reading invoices


def test_the_request_is_the_one_that_a_plan_accepts(openai, plan, readings):
    sign_in(openai, plan)
    openai.text = json.dumps(readings["S-01"][1])
    doc = Document.from_json(readings["S-01"][0])
    found = connect(openai, plan).extract(doc)
    assert found.answer == json.loads(openai.text) and found.usage["input_tokens"] == 1200 and found.usage["model"] == "gpt-6.2-sol"
    token, body = openai.requests[0]
    assert token == f"Bearer {openai.access}"
    assert set(body) == {"model", "instructions", "input", "store", "stream", "text"}  # a limit on the answer or a temperature would be refused
    assert body["store"] is False and body["stream"] is True and body["input"] == [{"role": "user", "content": render(doc, found.masked)}]
    assert body["text"]["format"] == {"type": "json_schema", "name": "invoice", "schema": SCHEMA, "strict": True}
    assert "TEST" not in json.dumps(body) and "S-01" not in json.dumps(body)


@pytest.mark.parametrize(("case", "says", "times"), [
    ("limit first", "limit of your ChatGPT plan is reached. Manage usage: https://chatgpt.com/settings/usage", 1), ("limit later", "limit of your ChatGPT plan is reached", 1),
    ("failed", "answered with an error", 1), (500, "answered with an error", 1), (404, "does not know the model", 1), ("cut", "did not finish", 1), ("incomplete", "did not finish", 1),
    ("refused", "declined", 1), ("offline", "could not be reached", 1), ("401", "did not accept the sign-in", 2),
])  # fmt: skip
def test_every_failure_is_a_plain_sentence_and_is_not_repeated(openai, plan, readings, case, says, times):
    sign_in(openai, plan)
    openai.case = case
    with pytest.raises(ExtractorError) as caught:
        connect(openai, plan).extract(Document.from_json(readings["S-01"][0]))
    assert says in str(caught.value) and "secret" not in str(caught.value) and len(openai.requests) == times


def test_a_token_that_is_refused_early_is_replaced(openai, plan, readings):
    sign_in(openai, plan)
    openai.case, openai.text = "401 once", json.dumps(readings["S-01"][1])
    assert connect(openai, plan).extract(Document.from_json(readings["S-01"][0])).answer
    assert openai.serial == 2 and len(openai.requests) == 2


# For one person only


def test_the_plan_is_never_picked_unasked_nor_shared(openai, plan, monkeypatch):
    sign_in(openai, plan)
    monkeypatch.delenv("LLM_PROVIDER")
    assert choose_provider() == "offline"
    monkeypatch.setenv("LLM_PROVIDER", "chatgpt")
    assert get_extractor(Settings()).name == "gpt-6.2-sol (ChatGPT plan)"
    with pytest.raises(SystemExit, match=r"invoices\.example"):
        get_extractor(Settings(allowed_hosts=("127.0.0.1", "invoices.example")))


def test_a_measurement_does_not_run_on_a_plan(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "eval"))
    import run_eval

    monkeypatch.setattr(run_eval, "load_dotenv", lambda _: None)
    monkeypatch.setenv("LLM_PROVIDER", "chatgpt")
    monkeypatch.setattr("sys.argv", ["run_eval.py", "dev", "--limit", "1"])
    with pytest.raises(SystemExit, match="Use an API key"):
        run_eval.main()


def test_the_sign_in_is_out_of_reach_for_git_and_never_printed(openai, plan, monkeypatch, capsys):
    assert "\n.chatgpt/\n" in (ROOT / ".gitignore").read_text(encoding="utf-8")
    monkeypatch.setattr(cp, "Plan", lambda: plan)
    assert cp.command("status") == 1
    sign_in(openai, plan)
    assert cp.command("status") == 0 and cp.command("models") == 0
    shown = capsys.readouterr().out
    assert "ethan@example.com" in shown and "gpt-6.2-sol" in shown and "inner" not in shown and "secret" not in shown
