"""Temporary gateway on 127.0.0.1:8766. It does not bind port 8765."""
import json
import threading
import time
import urllib.request

import pytest
from http.server import ThreadingHTTPServer
from io import StringIO

from jarvis_v1.desktop.stream_client import STREAM_DEADLINE_S, read_ndjson
from jarvis_v1.performance.temp_stream_gateway import StreamTrial, make_handler, port_allowed

TOKEN = "wave06-synthetic-token-000000000001"
HOST = "127.0.0.1"
PORT = 8766


def source(prompt, *, stream, timeout, is_cancelled=None, close_holder=None):
    del stream, timeout
    if "probe-stall" in prompt:
        close_holder["reason"] = "UPSTREAM_STALL"
        close_holder["closed"] = True
        return
    if "probe-slow" in prompt:
        yield "parziale"
        time.sleep(0.4)
        if is_cancelled():
            return
        yield "ancora"
        return
    if "Sei Jarvis" in prompt:
        yield "desktop-prompt"
        return
    if "Sei Mistral" in prompt:
        yield "telegram-prompt"
        return
    yield "risposta"


@pytest.fixture(scope="module")
def gateway():
    if not port_allowed(PORT, ""):
        raise RuntimeError("8766 refused")
    if port_allowed(8765, ""):
        raise RuntimeError("8765 must stay closed without the activation flag")
    log = StringIO()
    server = ThreadingHTTPServer((HOST, PORT), make_handler(
        StreamTrial(TOKEN, chunk_source=source, log=log), PORT))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def _read(text, is_cancelled=None, token=TOKEN):
    return read_ndjson(HOST, PORT, token, text, [], is_cancelled or (lambda: False), timeout=3)


def test_deadline_constant_stays_at_ninety_seconds():
    assert STREAM_DEADLINE_S == 90


def test_temporary_health_and_rejected_auth(gateway):
    del gateway
    with urllib.request.urlopen(f"http://{HOST}:{PORT}/v1/jarvis/health", timeout=3) as response:
        payload = json.loads(response.read().decode("utf-8"))
    assert payload["ok"] is True
    assert payload["port"] == 8766
    denied = _read("probe-ok", token="n")
    assert denied["state"] == "UNAUTHORIZED"


def test_completed_stream_is_not_cancelled(gateway):
    del gateway
    result = _read("probe-ok")
    assert result["state"] == "COMPLETED"
    assert result["reason"] == "MODEL_DONE"
    assert result["text"] == "desktop-prompt"
    assert result["state"] != "CANCELLED"
    identity = _read("come ti chiami")
    assert identity["state"] == "COMPLETED"
    assert "jarvis" in identity["text"].casefold()


def test_stall_is_timeout_not_cancelled(gateway):
    del gateway
    result = _read("probe-stall")
    assert result["state"] == "TIMEOUT"
    assert result["reason"] == "UPSTREAM_STALL"
    assert result["state"] != "CANCELLED"


def test_user_cancel_is_the_only_cancelled_result(gateway):
    del gateway
    holder = {"stop": False}

    def is_cancelled():
        return holder["stop"]

    def register(close):
        holder["close"] = close

    is_cancelled.register = register
    box = {}

    def work():
        box["value"] = read_ndjson(HOST, PORT, TOKEN, "probe-slow", [], is_cancelled, timeout=3)

    worker = threading.Thread(target=work)
    worker.start()
    for _ in range(50):
        if holder.get("close"):
            break
        time.sleep(0.02)
    time.sleep(0.05)
    holder["stop"] = True
    holder["close"]()
    worker.join(3)
    assert box["value"]["state"] == "CANCELLED"
    assert box["value"]["reason"] == "USER_CANCEL"


def test_telegram_prompt_stays_distinct(gateway):
    del gateway
    import http.client
    body = json.dumps({"text": "come ti chiami", "history": [], "channel": "telegram", "stream": True}).encode()
    conn = http.client.HTTPConnection(HOST, PORT, timeout=3)
    conn.request("POST", "/v1/jarvis/chat", body, {
        "Content-Type": "application/json",
        "Authorization": "Bearer " + TOKEN,
    })
    response = conn.getresponse()
    raw = response.read().decode("utf-8")
    conn.close()
    assert "telegram-prompt" in raw
    assert "desktop-prompt" not in raw
