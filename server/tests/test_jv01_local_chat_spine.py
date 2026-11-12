"""JV-06 local chat spine. The gateway and Ollama stay mocked."""
import json

from jarvis_v1 import local_chat_cli
from jarvis_v1 import ministral_chat


def test_empty_text_does_not_call_the_gateway(tmp_path):
    def _ask(*_a, **_k):
        raise AssertionError("gateway called")

    result = local_chat_cli.run_turn("  ", diag_path=tmp_path / "diag.jsonl", ask=_ask)
    assert result["ok"] is False
    assert result["error"] == "EMPTY_TEXT"
    assert result["diag"]["prompt_chars"] == 2
    assert "reply" not in result["diag"]


def test_diag_line_keeps_counts_and_drops_text(tmp_path):
    secret = "TOP_SECRET_GATEWAY_TOKEN"
    prompt = "messaggio privato " + secret
    reply = "risposta privata " + secret

    def _ask(text, history, timeout=None):
        assert text == prompt
        return {"ok": True, "reply": reply, "latency_ms": 12.5}

    diag = tmp_path / "diag.jsonl"
    result = local_chat_cli.run_turn(prompt, diag_path=diag, ask=_ask)
    line = diag.read_text(encoding="utf-8")
    assert result["reply"] == reply
    assert secret not in line
    assert prompt not in line
    assert reply not in line
    record = json.loads(line)
    assert record["ok"] is True
    assert record["path"] == "gateway"
    assert record["prompt_chars"] == len(prompt)
    assert record["reply_chars"] == len(reply)
    assert set(record) == set(local_chat_cli.DIAG_KEYS)


def test_consecutive_mocked_turns_append_separate_lines(tmp_path):
    calls = {"n": 0}

    def _ask(text, history, timeout=None):
        calls["n"] += 1
        return {"ok": True, "reply": f"ok-{calls['n']}", "latency_ms": calls["n"]}

    diag = tmp_path / "diag.jsonl"
    first = local_chat_cli.run_turn("uno", diag_path=diag, ask=_ask)
    second = local_chat_cli.run_turn("due", diag_path=diag, ask=_ask)
    rows = [json.loads(line) for line in diag.read_text(encoding="utf-8").splitlines()]
    assert first["ok"] and second["ok"]
    assert [row["reply_chars"] for row in rows] == [len("ok-1"), len("ok-2")]


def test_malformed_gateway_payload_is_explained(monkeypatch):
    monkeypatch.setenv("JARVIS_MINISTRAL_GATEWAY_URL", "http://127.0.0.1:8765")
    monkeypatch.setenv("JARVIS_MINISTRAL_GATEWAY_TOKEN", "secret")

    class Bad:
        status = 200

        def read(self):
            return b"not-json"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    result = local_chat_cli.run_turn("ciao", ask=lambda *a, **k: ministral_chat.ask_mistral_direct(
        "ciao", [], opener=lambda *a, **k: Bad()))
    assert result["error"] == "GATEWAY_INVALID_RESPONSE"
    assert local_chat_cli.explain(result) == "Risposta gateway non valida."


def test_loading_timeout_message_is_specific(monkeypatch):
    message = local_chat_cli.explain(
        {"ok": False, "error": "GATEWAY_HTTP_5XX", "gateway_error": "MODEL_LOADING_TIMEOUT"})
    assert "caricarsi" in message
    unreachable = local_chat_cli.explain(
        {"ok": False, "error": "GATEWAY_HTTP_5XX", "gateway_error": "OLLAMA_UNREACHABLE"})
    assert "non raggiungibile" in unreachable
    monkeypatch.setenv("JARVIS_MINISTRAL_GATEWAY_URL", "http://127.0.0.1:8765")
    monkeypatch.setenv("JARVIS_MINISTRAL_GATEWAY_TOKEN", "secret")
    timeout = local_chat_cli.run_turn(
        "ciao", ask=lambda *a, **k: {"ok": False, "error": "GATEWAY_TIMEOUT", "latency_ms": 1000})
    failed = local_chat_cli.run_turn(
        "ciao", ask=lambda *a, **k: {
            "ok": False, "error": "GATEWAY_HTTP_5XX", "gateway_error": "MODEL_CALL_FAILED",
            "latency_ms": 20})
    assert "Tempo scaduto" in local_chat_cli.explain(timeout)
    assert "modello locale non disponibile" in local_chat_cli.explain(failed)


def test_http_502_exposes_stable_gateway_code_without_the_suffix(monkeypatch):
    monkeypatch.setenv("JARVIS_MINISTRAL_GATEWAY_URL", "http://127.0.0.1:8765")
    monkeypatch.setenv("JARVIS_MINISTRAL_GATEWAY_TOKEN", "secret")
    import io
    import urllib.error

    body = b'{"ok": false, "error": "MODEL_CALL_FAILED: prompt privato non va nei log"}'

    def opener(req, timeout=None):
        raise urllib.error.HTTPError("url", 502, "bad", {}, io.BytesIO(body))

    result = ministral_chat.ask_mistral_direct("prompt privato", [], opener=opener)
    assert result["error"] == "GATEWAY_HTTP_5XX"
    assert result["gateway_error"] == "MODEL_CALL_FAILED"
    assert "privato" not in json.dumps(result)


def test_load_local_env_reads_token_name_only(tmp_path, monkeypatch):
    monkeypatch.delenv("JARVIS_MINISTRAL_GATEWAY_URL", raising=False)
    monkeypatch.delenv("JARVIS_MINISTRAL_GATEWAY_TOKEN", raising=False)
    monkeypatch.delenv("NEXUS_LOCAL_INFERENCE_GATEWAY_TOKEN", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "UNRELATED=secret-value\nNEXUS_LOCAL_INFERENCE_GATEWAY_TOKEN=local-token-value\n",
        encoding="utf-8")
    local_chat_cli.load_local_gateway_env(env_file)
    assert os_url() == "http://127.0.0.1:8765"
    assert os_token() == "local-token-value"


def os_url():
    import os
    return os.environ.get("JARVIS_MINISTRAL_GATEWAY_URL")


def os_token():
    import os
    return os.environ.get("JARVIS_MINISTRAL_GATEWAY_TOKEN")


def test_script_success_and_failure_exit_codes(monkeypatch, capsys, tmp_path):
    import importlib.util
    script = local_chat_cli.repo_root() / "scripts" / "jv01_local_chat.py"
    spec = importlib.util.spec_from_file_location("jv01_local_chat", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "load_local_gateway_env", lambda: None)
    monkeypatch.setattr(module, "run_turn", lambda text, timeout=None, diag_path=None: {
        "ok": True, "reply": "locale", "error": None})
    assert module.main(["--text", "ciao", "--diag", str(tmp_path / "d.jsonl")]) == 0
    monkeypatch.setattr(module, "run_turn", lambda text, timeout=None, diag_path=None: {
        "ok": False, "error": "GATEWAY_CONNECT_ERROR"})
    assert module.main(["--text", "ciao", "--diag", str(tmp_path / "d.jsonl")]) == 1
    monkeypatch.setattr(module, "run_turn", lambda text, timeout=None, diag_path=None: {
        "ok": False, "error": "EMPTY_TEXT"})
    assert module.main(["--text", " ", "--diag", str(tmp_path / "d.jsonl")]) == 2
