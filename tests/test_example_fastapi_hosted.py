"""examples/fastapi-hosted/app.py against a stand-in for the hosted API (no network)."""
import importlib.util
import json
import logging
import pathlib
import re

import pytest

APP = pathlib.Path(__file__).resolve().parent.parent / "examples" / "fastapi-hosted" / "app.py"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"


def test_example_compiles():
    compile(APP.read_text(), str(APP), "exec")


@pytest.fixture
def env(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    testclient = pytest.importorskip("fastapi.testclient")  # needs httpx
    httpx = pytest.importorskip("httpx")
    monkeypatch.delenv("TENKYU_KEY", raising=False)
    monkeypatch.setenv("TENKYU_API_KEY", "tk_test_" + "x" * 43)
    monkeypatch.setenv("TENKYU_BASE_URL", "https://tenkyu.test")
    monkeypatch.setenv("LOCAL_GUARD_DB", str(tmp_path / "local.db"))
    monkeypatch.setenv("GRANT", "500")
    spec = importlib.util.spec_from_file_location("hosted_example_app", APP)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    seen = []

    def serve(handler):
        def wrapped(request):
            seen.append(request)
            return handler(request)
        mod.http = httpx.Client(base_url=mod.BASE_URL, headers={"Authorization": "Bearer " + "tk_test_" + "x" * 43},
                                transport=httpx.MockTransport(wrapped), timeout=httpx.Timeout(1.5))
    return testclient.TestClient(mod.app), mod, serve, seen, httpx


def signup(c, email="maya@gmail.com"):
    return c.post("/signup", json={"email": email, "device_id": "dev-1"}, headers={"user-agent": UA, "x-forwarded-for": "203.0.113.7"})


def test_hosted_allow_grants_credit_fraction_and_sends_the_visitor_signals(env):
    c, mod, serve, seen, httpx = env
    serve(lambda r: httpx.Response(200, json={"id": "dec_1", "action": "allow", "credit_fraction": 1.0, "mode": "test"}))
    r = signup(c).json()
    assert r == {"ok": True, "credits": 500, "action": "allow", "source": "hosted", "decision_id": "dec_1", "mode": "test"}
    req = seen[0]
    assert str(req.url) == "https://tenkyu.test/v1/check" and req.headers["authorization"].startswith("Bearer tk_test_")
    body = json.loads(req.content)
    assert body["email"] == "maya@gmail.com" and body["user_agent"] == UA and body["device_id"] == "dev-1"
    assert re.fullmatch(r"[0-9a-f-]{36}", body["request_id"]) and "context" not in body


def test_review_and_block_follow_credit_fraction(env):
    c, mod, serve, seen, httpx = env
    serve(lambda r: httpx.Response(200, json={"id": "dec_2", "action": "review", "credit_fraction": 0.25}))
    assert signup(c).json()["credits"] == 125
    serve(lambda r: httpx.Response(200, json={"id": "dec_3", "action": "block", "credit_fraction": 0.0}))
    assert signup(c, "x@gmail.com").json()["credits"] == 0


@pytest.mark.parametrize("answer", ["timeout", 500, 503, 429, "degraded"])
def test_every_outage_falls_back_to_the_local_guard(env, answer):
    c, mod, serve, seen, httpx = env

    def handler(r):
        if answer == "timeout":
            raise httpx.ReadTimeout("slow")
        if answer == "degraded":
            return httpx.Response(200, json={"id": "dec_x", "action": "allow", "credit_fraction": 1.0, "degraded": True})
        return httpx.Response(answer, json={"error": {"code": "x", "message": "x"}})
    serve(handler)
    r = signup(c).json()
    assert r["source"] == "local" and r["ok"] is True and r["credits"] == 500  # the local Guard allows a clean browser signup
    assert r["decision_id"] is None and r["mode"] is None  # nothing to send to /v1/outcome on the fallback


def test_a_bad_key_is_logged_loudly_and_falls_back(env, caplog):
    c, mod, serve, seen, httpx = env
    serve(lambda r: httpx.Response(401, json={"error": {"code": "unauthorized", "message": "missing or invalid API key"}}))
    with caplog.at_level(logging.ERROR, logger="signup"):
        assert signup(c).json()["source"] == "local"
    assert any("check TENKYU_API_KEY" in m for m in caplog.messages)
    assert not any("TENKYU_KEY" in m for m in caplog.messages)


def test_a_fresh_request_id_per_signup(env):
    c, mod, serve, seen, httpx = env
    serve(lambda r: httpx.Response(200, json={"id": "dec_1", "action": "allow", "credit_fraction": 1.0}))
    signup(c, "a@gmail.com")
    signup(c, "b@gmail.com")
    assert json.loads(seen[0].content)["request_id"] != json.loads(seen[1].content)["request_id"]


def test_a_webhook_check_carries_the_context_and_a_stable_request_id(env):
    c, mod, serve, seen, httpx = env
    serve(lambda r: httpx.Response(200, json={"id": "dec_1", "action": "allow", "credit_fraction": 1.0}))
    d = mod.hosted_check({"email": "maya@gmail.com", "context": "server_webhook", "links": None}, request_id="clerk_user_1")
    assert d["action"] == "allow"
    body = json.loads(seen[0].content)
    assert body == {"email": "maya@gmail.com", "context": "server_webhook", "links": None, "request_id": "clerk_user_1"}


def _load_with(monkeypatch, tmp_path, **env_vars):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    monkeypatch.setenv("LOCAL_GUARD_DB", str(tmp_path / "local.db"))
    for name in ("TENKYU_BASE_URL", "TENKYU_URL", "TENKYU_KEY", "TENKYU_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    if "TENKYU_API_KEY" not in env_vars and "TENKYU_KEY" not in env_vars:
        monkeypatch.setenv("TENKYU_API_KEY", "tk_test_" + "x" * 43)
    for k, v in env_vars.items():
        monkeypatch.setenv(k, v)
    spec = importlib.util.spec_from_file_location("hosted_example_app_url", APP)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_base_url_is_tenkyu_base_url_and_the_old_tenkyu_url_still_works(tmp_path, monkeypatch):
    assert _load_with(monkeypatch, tmp_path).BASE_URL == "https://api.tenkyu.dev"
    assert _load_with(monkeypatch, tmp_path, TENKYU_BASE_URL="http://127.0.0.1:8080").BASE_URL == "http://127.0.0.1:8080"
    assert _load_with(monkeypatch, tmp_path, TENKYU_URL="http://127.0.0.1:8081").BASE_URL == "http://127.0.0.1:8081"  # deprecated alias
    both = _load_with(monkeypatch, tmp_path, TENKYU_BASE_URL="http://127.0.0.1:1", TENKYU_URL="http://127.0.0.1:2")
    assert both.BASE_URL == "http://127.0.0.1:1"  # the new name wins


def test_the_key_is_tenkyu_api_key_and_the_old_tenkyu_key_still_works(tmp_path, monkeypatch):
    new = "tk_test_" + "n" * 43
    old = "tk_test_" + "o" * 43
    assert _load_with(monkeypatch, tmp_path).API_KEY == "tk_test_" + "x" * 43
    assert _load_with(monkeypatch, tmp_path, TENKYU_API_KEY=new, TENKYU_KEY=old).API_KEY == new  # the new name wins
    assert _load_with(monkeypatch, tmp_path, TENKYU_KEY=old).API_KEY == old  # deprecated alias, used only when the new name is unset


@pytest.mark.parametrize("value", ["", "   ", "tk test", "tk_test_\nx", "tk_test_\u05d0"])
def test_an_empty_or_invalid_key_is_named_in_the_log_and_no_bearer_header_is_sent(tmp_path, monkeypatch, caplog, value):
    httpx = pytest.importorskip("httpx")
    testclient = pytest.importorskip("fastapi.testclient")
    mod = _load_with(monkeypatch, tmp_path, TENKYU_API_KEY=value)
    assert mod.API_KEY == "" and "authorization" not in {k.lower() for k in mod.http.headers}
    seen = []
    mod.http = httpx.Client(base_url=mod.BASE_URL, transport=httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(500)))
    with caplog.at_level(logging.ERROR, logger="signup"):
        r = signup(testclient.TestClient(mod.app)).json()
    assert r["source"] == "local" and r["ok"] is True and r["credits"] == 500  # the signup still works
    assert seen == []  # nothing was sent, so no empty "Authorization: Bearer" either
    assert any("TENKYU_API_KEY is empty or invalid" in m for m in caplog.messages)
    assert not any("hosted check failed" in m for m in caplog.messages)
    assert not any(value.strip() and value.strip() in m for m in caplog.messages)  # the key is never logged
