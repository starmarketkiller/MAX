"""Desktop reader for the isolated NDJSON gateway.

The live full-body gateway is unchanged. This reader is used only when a
caller points it at a streaming port.
"""
from __future__ import annotations

import json
import socket

import http.client


def read_ndjson(host: str, port: int, token: str, text: str, history: list, is_cancelled,
                timeout: float = 90) -> dict:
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
