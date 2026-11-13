"""Desktop reader for the streaming gateway.

The desktop chat route is this reader. It uses the gateway URL and token
already loaded for the window. It does not look at a second experimental flag.
"""
from __future__ import annotations

import json
import os
import socket
from urllib.parse import urlparse

import http.client

from jarvis_v1.local_chat_cli import LOCAL_GATEWAY_URL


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
                           timeout: float = 90) -> dict:
    target = configured_target()
    if target is None:
        return {"ok": False, "text": "", "state": "UNAUTHORIZED", "error": "GATEWAY_NOT_CONFIGURED"}
    host, port, token = target
    if len(token) < 32:
        return {"ok": False, "text": "", "state": "UNAUTHORIZED", "error": "GATEWAY_NOT_CONFIGURED"}
    return read_ndjson(host, port, token, text, history, is_cancelled,
                       timeout=timeout, on_token=on_token)


def read_ndjson(host: str, port: int, token: str, text: str, history: list, is_cancelled,
                timeout: float = 90, on_token=None) -> dict:
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    registered = getattr(is_cancelled, "register", None)
    if registered is not None:
        registered(conn.close)
    body = json.dumps({
        "text": text, "history": history, "channel": "desktop", "stream": True, "deadline_s": timeout,
    }).encode("utf-8")
    parts = []
    try:
        conn.request("POST", "/v1/jarvis/chat", body, {
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token,
        })
        response = conn.getresponse()
        if response.status == 401:
            return {"ok": False, "text": "", "state": "UNAUTHORIZED", "error": "UNAUTHORIZED"}
        while True:
            if is_cancelled():
                conn.close()
                return {"ok": False, "text": "".join(parts), "state": "CANCELLED", "partial": True}
            line = response.readline()
            if not line:
                break
            item = json.loads(line.decode("utf-8"))
            if item.get("token"):
                parts.append(item["token"])
                if on_token is not None:
                    on_token(item["token"])
            if item.get("done"):
                state = item.get("state") or "COMPLETED"
                final = item.get("reply") if state == "COMPLETED" and item.get("reply") else "".join(parts)
                return {"ok": state == "COMPLETED", "text": final, "state": state,
                        "partial": bool(item.get("partial"))}
        if is_cancelled():
            return {"ok": False, "text": "".join(parts), "state": "CANCELLED", "partial": True}
        return {"ok": False, "text": "".join(parts), "state": "INTERRUPTED", "partial": True}
    except (http.client.HTTPException, socket.error, TimeoutError, json.JSONDecodeError, OSError):
        return {"ok": False, "text": "".join(parts), "state": "CANCELLED" if is_cancelled() else "INTERRUPTED",
                "partial": True}
    finally:
        conn.close()
