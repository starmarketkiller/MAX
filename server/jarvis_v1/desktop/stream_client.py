"""Desktop reader for the streaming gateway.

The desktop chat route is this reader. It uses the gateway URL and token
already loaded for the window. It does not look at a second experimental flag.
"""
from __future__ import annotations

import json
import os
import socket
import time
from urllib.parse import urlparse

import http.client

from jarvis_v1.local_chat_cli import LOCAL_GATEWAY_URL

from .stream_turn import classify_client_end

# Request budget sent to the gateway. It stays 90 seconds.
# A flowing reply is not cancelled when this budget passes.
# A socket that stays silent still ends as a timeout.
STREAM_DEADLINE_S = 90


def configured_target() -> tuple[str, int, str] | None:
    url = os.environ.get("JARVIS_MINISTRAL_GATEWAY_URL", "").strip() or LOCAL_GATEWAY_URL
    token = os.environ.get("JARVIS_MINISTRAL_GATEWAY_TOKEN", "")
    parsed = urlparse(url)
    host = parsed.hostname or ""
    if host not in {"127.0.0.1", "localhost"}:
        return None
    port = parsed.port or 8765
    return host, port, token


def read_configured_stream(text: str, history: list, is_cancelled, on_token=None,
                           timeout: float = STREAM_DEADLINE_S) -> dict:
    target = configured_target()
    if target is None:
        return {"ok": False, "text": "", "state": "UNAUTHORIZED", "error": "GATEWAY_NOT_CONFIGURED"}
    host, port, token = target
    if len(token) < 32:
        return {"ok": False, "text": "", "state": "UNAUTHORIZED", "error": "GATEWAY_NOT_CONFIGURED"}
    return read_ndjson(host, port, token, text, history, is_cancelled,
                       timeout=timeout, on_token=on_token)


def _finish(parts: list[str], events: int, started: float, *, user_cancel: bool,
            server_state: str | None, server_reason: str | None, error_class: str | None,
            saw_done: bool) -> dict:
    end = classify_client_end(
        user_cancel=user_cancel, server_state=server_state, server_reason=server_reason,
        error_class=error_class, saw_done=saw_done)
    return {"ok": end["state"] == "COMPLETED", "text": "".join(parts), "state": end["state"],
            "reason": end["reason"], "partial": end["partial"], "token_events": events,
            "error_class": error_class, "elapsed_ms": round((time.monotonic() - started) * 1000, 2)}


def read_ndjson(host: str, port: int, token: str, text: str, history: list, is_cancelled,
                timeout: float = STREAM_DEADLINE_S, on_token=None) -> dict:
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    registered = getattr(is_cancelled, "register", None)
    if registered is not None:
        registered(conn.close)
    body = json.dumps({
        "text": text, "history": history, "channel": "desktop", "stream": True, "deadline_s": timeout,
    }).encode("utf-8")
    parts = []
    events = 0
    started = time.monotonic()
    try:
        conn.request("POST", "/v1/jarvis/chat", body, {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token,
        })
        response = conn.getresponse()
        if response.status == 401:
            return {"ok": False, "text": "", "state": "UNAUTHORIZED", "reason": "UNAUTHORIZED",
                    "error": "UNAUTHORIZED", "partial": False, "token_events": 0}
        if response.status in {502, 504}:
            raw = response.read()
            try:
                item = json.loads(raw.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return _finish(parts, events, started, user_cancel=is_cancelled(),
                               server_state=None, server_reason=None,
                               error_class="JSONDecodeError", saw_done=False)
            return _finish(parts, events, started, user_cancel=is_cancelled(),
                           server_state=item.get("state"),
                           server_reason=item.get("reason") or item.get("error"),
                           error_class=None, saw_done=True)
        while True:
            if is_cancelled():
                conn.close()
                return _finish(parts, events, started, user_cancel=True, server_state=None,
                               server_reason=None, error_class=None, saw_done=False)
            line = response.readline()
            if not line:
                break
            try:
                item = json.loads(line.decode("utf-8"))
            except json.JSONDecodeError:
                return _finish(parts, events, started, user_cancel=is_cancelled(),
                               server_state=None, server_reason=None,
                               error_class="JSONDecodeError", saw_done=False)
            if item.get("token"):
                events += 1
                parts.append(item["token"])
                if on_token is not None:
                    on_token(item["token"])
            if item.get("done"):
                state = item.get("state") or "COMPLETED"
                if state == "COMPLETED" and item.get("reply"):
                    parts = [item["reply"]]
                return _finish(parts, events, started, user_cancel=is_cancelled(),
                               server_state=state, server_reason=item.get("reason"),
                               error_class=None, saw_done=True)
        return _finish(parts, events, started, user_cancel=is_cancelled(), server_state=None,
                       server_reason=None, error_class=None, saw_done=False)
    except json.JSONDecodeError:
        return _finish(parts, events, started, user_cancel=is_cancelled(), server_state=None,
                       server_reason=None, error_class="JSONDecodeError", saw_done=False)
    except TimeoutError:
        return _finish(parts, events, started, user_cancel=is_cancelled(), server_state=None,
                       server_reason=None, error_class="TimeoutError", saw_done=False)
    except (http.client.HTTPException, socket.error, OSError) as exc:
        return _finish(parts, events, started, user_cancel=is_cancelled(), server_state=None,
                       server_reason=None, error_class=type(exc).__name__, saw_done=False)
    finally:
        conn.close()
