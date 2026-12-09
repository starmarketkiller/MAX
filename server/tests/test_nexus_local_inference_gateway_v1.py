"""NEXUS Local Inference Gateway V1 - the only thing Render is ever allowed
to reach over the tunnel; Ollama itself stays on 127.0.0.1 and is never
exposed directly. Tests the pure interpret() core (call_local_model
monkeypatched - no real Ollama needed) and the HTTP boundary (auth,
request-size limit, unknown-endpoint rejection) against a real, ephemeral,
localhost-only server instance.
"""
import http.client
import importlib.util
import json
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GATEWAY_PATH = ROOT / "LocalBridge" / "nexus_local_inference_gateway.py"

spec = importlib.util.spec_from_file_location("nexus_local_inference_gateway", GATEWAY_PATH)
gw = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = gw
spec.loader.exec_module(gw)


VALID_OUTPUT = {
    "intent": "QUERY", "goal": None, "confidence": 0.9, "referenced_task_id": None,
    "recommended_action": None, "target_agent": None, "skill": None, "provider_preference": None,
    "needs_clarification": False, "clarification_question": None, "risk_level": "LOW",
    "reason_summary": "test",
}


def _fake_call(success=True, response_text=None, error=None):
    def _call(prompt, model=None, timeout=None, json_mode=False, ensure_single_resident=True):
        return {"success": success, "response_text": response_text, "error": error}
    return _call


# interpret() - pure core, no HTTP -----------------------------------------
def test_interpret_returns_valid_output_for_a_well_formed_model_response():
    call = _fake_call(response_text=json.dumps(VALID_OUTPUT))
    result = gw.interpret("Che facciamo adesso?", {"candidate_task_ids": []}, call_local_model=call)
    assert result["ok"] is True
    assert result["output"]["intent"] == "QUERY"


def test_interpret_rejects_a_referenced_task_id_not_in_candidates():
    bad = dict(VALID_OUTPUT, referenced_task_id="TASK_NOT_REAL")
    call = _fake_call(response_text=json.dumps(bad))
    result = gw.interpret("approvo", {"candidate_task_ids": ["TASK_REAL"]}, call_local_model=call)
    assert result["ok"] is False
    assert result["status"] == 422
    assert "CANDIDATES" in result["error"]


def test_interpret_accepts_a_referenced_task_id_that_is_in_candidates():
    good = dict(VALID_OUTPUT, intent="APPROVAL", referenced_task_id="TASK_REAL")
    call = _fake_call(response_text=json.dumps(good))
    result = gw.interpret("approvo", {"candidate_task_ids": ["TASK_REAL"]}, call_local_model=call)
    assert result["ok"] is True


def test_interpret_rejects_malformed_json():
    call = _fake_call(response_text="not json at all {{{")
    result = gw.interpret("ciao", {}, call_local_model=call)
    assert result["ok"] is False
    assert result["status"] == 422


def test_interpret_rejects_schema_invalid_output():
    bad = dict(VALID_OUTPUT); bad["intent"] = "NOT_A_REAL_INTENT"
    call = _fake_call(response_text=json.dumps(bad))
    result = gw.interpret("ciao", {}, call_local_model=call)
    assert result["ok"] is False
    assert result["status"] == 422


def test_interpret_handles_model_call_failure_cleanly():
    call = _fake_call(success=False, error="connection refused")
    result = gw.interpret("ciao", {}, call_local_model=call)
    assert result["ok"] is False
    assert result["status"] == 502


def test_interpret_handles_model_call_raising_an_exception():
    def _raising(*a, **k):
        raise TimeoutError("too slow")
    result = gw.interpret("ciao", {}, call_local_model=_raising)
    assert result["ok"] is False
    assert result["status"] == 502


def test_interpret_never_forwards_raw_ollama_responses_unvalidated():
    # Even a syntactically valid JSON object that isn't the router schema
    # (e.g. a raw Ollama-shaped payload) must be rejected, not passed through.
    call = _fake_call(response_text=json.dumps({"model": "x", "response": "hi"}))
    result = gw.interpret("ciao", {}, call_local_model=call)
    assert result["ok"] is False


# HTTP boundary - real ephemeral server --------------------------------------
@pytest.fixture
def live_server(monkeypatch):
    monkeypatch.setattr(gw.ollama_worker, "call_local_model", _fake_call(response_text=json.dumps(VALID_OUTPUT)))
    monkeypatch.setattr(gw.ollama_worker, "is_ollama_reachable", lambda timeout=2: True)
    gw._rate_limiter._hits.clear()
    gw.GatewayHandler.auth_token = "a" * 32
    server = ThreadingHTTPServer(("127.0.0.1", 0), gw.GatewayHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    thread.join(timeout=2)


def _post(server, path, body, token=None, headers=None):
    conn = http.client.HTTPConnection(*server.server_address, timeout=5)
    hdrs = {"Content-Type": "application/json"}
    if token is not None:
        hdrs["Authorization"] = f"Bearer {token}"
    if headers:
        hdrs.update(headers)
    data = body if isinstance(body, (bytes, type(None))) else json.dumps(body).encode()
    conn.request("POST", path, body=data, headers=hdrs)
    resp = conn.getresponse()
    payload = json.loads(resp.read())
    conn.close()
    return resp.status, payload


def test_gateway_binds_only_to_localhost(live_server):
    assert live_server.server_address[0] == "127.0.0.1"


def test_unknown_endpoint_is_rejected(live_server):
    status, _ = _post(live_server, "/v1/jarvis/not-a-real-route", {"text": "x"}, token="a" * 32)
    assert status == 404


def test_ollama_is_not_directly_exposed_through_the_gateway(live_server):
    # The gateway must never proxy straight to Ollama's own API surface.
    for path in ("/api/generate", "/api/version", "/api/tags"):
        status, _ = _post(live_server, path, {"text": "x"}, token="a" * 32)
        assert status == 404


def test_missing_auth_is_rejected(live_server):
    status, payload = _post(live_server, "/v1/jarvis/interpret", {"text": "ciao"})
    assert status == 401
    assert payload["ok"] is False


def test_wrong_auth_is_rejected(live_server):
    status, _ = _post(live_server, "/v1/jarvis/interpret", {"text": "ciao"}, token="wrong-token-wrong-token-wrong!!!")
    assert status == 401


def test_correct_auth_with_valid_body_succeeds(live_server):
    status, payload = _post(live_server, "/v1/jarvis/interpret",
                            {"text": "ciao", "context_packet": {"candidate_task_ids": []}}, token="a" * 32)
    assert status == 200
    assert payload["ok"] is True
    assert payload["output"]["intent"] == "QUERY"


def test_oversized_request_is_rejected(live_server):
    huge_text = "x" * (gw.MAX_REQUEST_BYTES + 1000)
    status, payload = _post(live_server, "/v1/jarvis/interpret", {"text": huge_text}, token="a" * 32)
    assert status == 413


def test_health_endpoint_needs_no_auth(live_server):
    conn = http.client.HTTPConnection(*live_server.server_address, timeout=5)
    conn.request("GET", "/v1/jarvis/health")
    resp = conn.getresponse()
    payload = json.loads(resp.read())
    conn.close()
    assert resp.status == 200
    assert payload["ok"] is True
    assert payload["liveness"] is True
    assert payload["service"] == "nexus-local-inference-gateway"
    assert payload["ollama_reachable"] is True
    assert payload["inference_verified"] is False


def test_rate_limit_rejects_after_threshold(live_server, monkeypatch):
    monkeypatch.setattr(gw, "_rate_limiter", gw._RateLimiter(per_minute=2))
    body = {"text": "ciao", "context_packet": {"candidate_task_ids": []}}
    statuses = [_post(live_server, "/v1/jarvis/interpret", body, token="a" * 32)[0] for _ in range(3)]
    assert statuses[:2] == [200, 200]
    assert statuses[2] == 429


# chat() / /v1/jarvis/chat - TELEGRAM_MISTRAL_DIRECT_MODE_V1 ----------------
def _fake_chat_call(success=True, response_text=None, error=None):
    def _call(prompt, model=None, timeout=None, json_mode=False, ensure_single_resident=True):
        assert json_mode is False  # chat() non deve mai forzare lo schema JSON del router
        return {"success": success, "response_text": response_text, "error": error}
    return _call


def test_complete_returns_raw_json_text_and_forces_json_mode():
    seen = {}

    def _call(prompt, model=None, timeout=None, json_mode=False, ensure_single_resident=True):
        seen["json_mode"] = json_mode
        seen["prompt"] = prompt
        return {"success": True, "response_text": '{"title":"kept"}', "error": None}

    result = gw.complete("already built", timeout=20, call_local_model=_call)
    assert result["ok"] is True
    assert result["output"]["text"] == '{"title":"kept"}'
    assert seen == {"json_mode": True, "prompt": "already built"}


def test_complete_does_not_validate_the_router_schema():
    def _call(prompt, model=None, timeout=None, json_mode=False, ensure_single_resident=True):
        return {"success": True, "response_text": "not the router schema", "error": None}

    result = gw.complete("prompt", call_local_model=_call)
    assert result["ok"] is True


def test_chat_returns_reply_for_well_formed_model_response():
    call = _fake_chat_call(response_text="Ciao! Come posso aiutarti?")
    result = gw.chat("ciao", [], call_local_model=call)
    assert result["ok"] is True
    assert result["output"]["reply"] == "Ciao! Come posso aiutarti?"


def test_chat_rejects_empty_text():
    result = gw.chat("   ", [], call_local_model=_fake_chat_call(response_text="x"))
    assert result["ok"] is False
    assert result["error"] == "EMPTY_TEXT"


def test_chat_handles_model_call_failure_cleanly():
    call = _fake_chat_call(success=False, error="connection refused")
    result = gw.chat("ciao", [], call_local_model=call)
    assert result["ok"] is False
    assert result["error"] == "OLLAMA_UNREACHABLE"
    assert result["status"] == 502


def test_chat_classifies_the_windows_connection_refused_text():
    message = (
        "HTTPConnectionPool(host='127.0.0.1', port=11434): Max retries exceeded with url: /api/generate "
        "(Caused by NewConnectionError(\"HTTPConnection(host='127.0.0.1', port=11434): "
        "Failed to establish a new connection: [WinError 10061] "
        "Impossibile stabilire la connessione. Rifiuto persistente del computer di destinazione\"))"
    )
    call = _fake_chat_call(success=False, error=message)
    result = gw.chat("ciao", [], call_local_model=call)
    assert result["error"] == "OLLAMA_UNREACHABLE"
    assert "Impossibile" not in result["error"]
    assert "11434" not in result["error"]
    loading = gw.chat("ciao", [], call_local_model=_fake_chat_call(
        success=False, error="Read timed out. (read timeout=90)"),
        probe_resident=lambda: False, probe_reachable=lambda: True)
    generating = gw.chat("ciao", [], call_local_model=_fake_chat_call(
        success=False, error="Read timed out. (read timeout=90)"),
        probe_resident=lambda: True, probe_reachable=lambda: True)
    down = gw.chat("ciao", [], call_local_model=_fake_chat_call(
        success=False, error="Read timed out."),
        probe_resident=lambda: False, probe_reachable=lambda: False)
    other = gw.chat("ciao", [], call_local_model=_fake_chat_call(
        success=False, error="HTTP 500 from runner"),
        probe_reachable=lambda: True, probe_resident=lambda: False)

    def _boom(*_a, **_k):
        raise RuntimeError("prompt privato non deve uscire")

    internal = gw.chat("prompt privato", [], call_local_model=_boom)
    assert loading["error"] == "MODEL_LOADING_TIMEOUT"
    assert generating["error"] == "GENERATION_TIMEOUT"
    aborted = gw.chat("ciao", [], call_local_model=_fake_chat_call(
        success=False,
        error="('Connection aborted.', TimeoutError('The read operation timed out'))"),
        probe_resident=lambda: True, probe_reachable=lambda: True)
    connect = gw.chat("ciao", [], call_local_model=_fake_chat_call(
        success=False, error="connect timeout"))
    assert aborted["error"] == "GENERATION_TIMEOUT"
    assert connect["error"] == "OLLAMA_UNREACHABLE"
    assert gw.CHAT_READ_TIMEOUT_SECONDS == 90
    assert down["error"] == "OLLAMA_UNREACHABLE"
    assert other["error"] == "MODEL_CALL_FAILED"
    assert internal["error"] == "INTERNAL_ERROR"
    assert "privato" not in json.dumps(internal)


def test_chat_passes_separate_connect_and_read_budgets():
    seen = {}

    def _call(prompt, model=None, timeout=None, json_mode=False, ensure_single_resident=True):
        seen["timeout"] = timeout
        return {"success": True, "response_text": "ok", "error": None}

    gw.chat("ciao", [], call_local_model=_call)
    assert seen["timeout"] == (gw.CONNECT_TIMEOUT_SECONDS, gw.CHAT_READ_TIMEOUT_SECONDS)
    assert gw.CONNECT_TIMEOUT_SECONDS <= 5
    assert gw.CHAT_READ_TIMEOUT_SECONDS >= 90
    assert gw.DEFAULT_TIMEOUT_SECONDS < gw.CHAT_READ_TIMEOUT_SECONDS


def test_chat_handles_empty_model_response():
    call = _fake_chat_call(response_text="   ")
    result = gw.chat("ciao", [], call_local_model=call)
    assert result["ok"] is False
    assert result["error"] == "EMPTY_MODEL_RESPONSE"


def test_chat_prompt_includes_bounded_history_not_unbounded():
    history = [{"role": "user", "text": f"msg{i}"} for i in range(50)]
    prompt = gw.build_chat_prompt("ultimo messaggio", history)
    assert prompt.count("msg") <= gw.CHAT_MAX_HISTORY_TURNS
    assert "msg49" in prompt  # solo la coda piu' recente, non l'inizio
    assert "msg0" not in prompt


def test_live_chat_endpoint_succeeds(live_server):
    status, payload = _post(live_server, "/v1/jarvis/chat",
                            {"text": "ciao", "history": []}, token="a" * 32)
    assert status == 200
    assert payload["ok"] is True
    assert "reply" in payload["output"]


def test_live_chat_endpoint_requires_auth(live_server):
    status, _ = _post(live_server, "/v1/jarvis/chat", {"text": "ciao"})
    assert status == 401


# LOCAL_INFERENCE_CONNECTIVITY_V1 - default timeout + startup warmup -------
def test_default_timeout_has_real_margin_for_a_cold_model_call():
    # T04: 11.98s a freddo e 0.72s a caldo sul modello gia' installato.
    # Il margine congelato e' 18s, quindi il budget e' 30s.
    assert gw.MODEL_BUDGET_SECONDS == 30
    assert gw.MODEL_BUDGET_SECONDS >= gw.MEASURED_COLD_START_SECONDS + gw.COLD_START_MARGIN_SECONDS
    assert gw.DEFAULT_TIMEOUT_SECONDS >= gw.MODEL_BUDGET_SECONDS


def test_warmup_model_calls_ollama_once_and_never_raises(monkeypatch, capsys):
    calls = []

    def _fake_call(prompt, model=None, timeout=None, json_mode=False, ensure_single_resident=True):
        calls.append({"prompt": prompt, "model": model, "json_mode": json_mode})
        return {"success": True, "response_text": "ciao", "wall_seconds": 1.23}

    monkeypatch.setattr(gw.ollama_worker, "call_local_model", _fake_call)
    gw._warmup_model()
    assert len(calls) == 1
    assert calls[0]["json_mode"] is False
    assert "warmup ok" in capsys.readouterr().out


def test_warmup_model_never_raises_even_if_ollama_call_fails(monkeypatch, capsys):
    def _raising_call(*a, **kw):
        raise ConnectionError("ollama down")

    monkeypatch.setattr(gw.ollama_worker, "call_local_model", _raising_call)
    gw._warmup_model()  # non deve mai propagare - solo loggare
    output = capsys.readouterr().out
    assert "warmup failed" in output
    assert "warmup ok" not in output


def test_warmup_empty_or_missing_model_is_not_ok(monkeypatch, capsys):
    def _empty(*a, **k):
        return {"success": True, "response_text": "  ", "wall_seconds": 0.01}

    monkeypatch.setattr(gw.ollama_worker, "call_local_model", _empty)
    gw._warmup_model()
    assert "warmup ok" not in capsys.readouterr().out

    def _missing(*a, **k):
        return {"success": False, "error": "MODEL_NOT_INSTALLED: ministral-3:3b", "response_text": None}

    monkeypatch.setattr(gw.ollama_worker, "call_local_model", _missing)
    gw._warmup_model()
    output = capsys.readouterr().out
    assert "warmup failed" in output
    assert "warmup ok" not in output


def test_unknown_process_model_is_refused_before_the_call(monkeypatch):
    monkeypatch.setenv("NEXUS_PROBE_LOCAL_MODEL", "not-a-known-model")
    called = []

    def _call(*args, **kwargs):
        called.append(1)
        return {"success": True, "response_text": "no"}

    result = gw.chat("ciao", [], call_local_model=_call)
    assert called == []
    assert result["ok"] is False
    assert result["status"] == 409
    assert "not replaced" in result["error"]


def test_explicit_process_model_is_passed_through(monkeypatch):
    monkeypatch.setenv("NEXUS_PROBE_LOCAL_MODEL", "qwen2.5:3b-instruct")
    seen = {}

    def _call(prompt, model=None, timeout=None, json_mode=False, ensure_single_resident=True):
        seen["model"] = model
        return {"success": True, "response_text": "risposta non vuota"}

    result = gw.chat("ciao", [], call_local_model=_call)
    assert result["ok"] is True
    assert seen["model"] == "qwen2.5:3b-instruct"


def test_chat_timeout_does_not_retry():
    calls = []

    def _call(*args, **kwargs):
        calls.append(1)
        raise TimeoutError("budget")

    result = gw.chat("ciao", [], call_local_model=_call)
    assert result["ok"] is False
    assert result["status"] == 502
    assert calls == [1]
