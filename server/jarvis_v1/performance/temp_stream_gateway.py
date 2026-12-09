"""Temporary streaming gateway for JV-25. It binds only to 127.0.0.1:8766.

The process on port 8765 is never started or stopped here. Ollama is called
with the resident model and is not reconfigured.
"""
from __future__ import annotations

import hmac
import http.client
import importlib.util
import json
import os
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from jarvis_v1.performance.stream_candidate import consume_stream

_GATEWAY = Path(__file__).resolve().parents[3] / "LocalBridge" / "nexus_local_inference_gateway.py"
_SPEC = importlib.util.spec_from_file_location("jv25s_gateway", _GATEWAY)
_GATEWAY_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_GATEWAY_MODULE)

OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
MODEL = "ministral-3:3b"
HOST = "127.0.0.1"
ONLY_PORT = 8766


def ollama_chunks(prompt: str, *, stream: bool, timeout: float, is_cancelled=None, close_holder=None):
    """Read Ollama and close the socket when is_cancelled becomes true.

    Closing the socket is recorded in close_holder. It is not proof that the
    sampler inside Ollama has stopped.
    """
    is_cancelled = is_cancelled or (lambda: False)
    holder = close_holder if close_holder is not None else {}
    from orchestrator_v1.core import resource_lease  # coordinamento risorse
    allowed, why = resource_lease.model_load_allowed()
    if not allowed:
        holder["reason"] = why
        holder["blocked_by_lease"] = True
        return
    payload = json.dumps({
        "model": MODEL, "prompt": prompt, "stream": stream, "options": {"num_ctx": 8192},
    }).encode("utf-8")
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=timeout)
    try:
        conn.request("POST", "/api/generate", payload, {"Content-Type": "application/json"})
        response = conn.getresponse()
        if not stream:
            body = json.loads(response.read().decode("utf-8"))
            text = body.get("response") or ""
            if text:
                yield text
            return
        while True:
            if is_cancelled():
                started = time.perf_counter()
                conn.close()
                holder["closed"] = True
                holder["reason"] = holder.get("reason") or "USER_CANCEL"
                holder["close_s"] = round(time.perf_counter() - started, 6)
                return
            try:
                line = response.readline()
            except (TimeoutError, socket.timeout):
                conn.close()
                holder["closed"] = True
                holder["reason"] = "UPSTREAM_STALL"
                holder["error_class"] = "TimeoutError"
                return
            if not line:
                break
            if not line.strip():
                continue
            try:
                item = json.loads(line.decode("utf-8"))
            except json.JSONDecodeError:
                conn.close()
                holder["closed"] = True
                holder["reason"] = "PARSE_ERROR"
                holder["error_class"] = "JSONDecodeError"
                return
            piece = item.get("response") or ""
            if piece:
                yield piece
            if item.get("done"):
                return
    finally:
        if not holder.get("closed"):
            conn.close()


def run_generation(chunks, *, authorized: bool, deadline_s: float, on_token, clock=None):
    """Forward tokens until the deadline, then keep reading the model."""
    clock = clock or time.perf_counter
    started = clock()
    timed_out = {"value": False}

    def emit(chunk):
        if clock() - started > deadline_s:
            timed_out["value"] = True
        on_token(chunk)

    result = consume_stream(chunks, authorized=authorized, clock=lambda: clock() - started, on_token=emit)
    result["timed_out"] = timed_out["value"] and result.get("started")
    if not authorized:
        result["error"] = "UNAUTHORIZED"
    elif result["timed_out"] and not result["text"]:
        result["ok"] = False
        result["error"] = "TIMEOUT"
    return result


class StreamTrial:
    def __init__(self, token: str, *, chunk_source=None, log):
        self.token = token
        self.chunk_source = chunk_source or ollama_chunks
        self.log = log

    def authorized(self, header: str) -> bool:
        if not header.startswith("Bearer ") or len(header) < 8:
            return False
        return hmac.compare_digest(header[7:], self.token)

    def handle(self, body: dict, on_token, *, cancel=None, close_holder=None):
        channel = _GATEWAY_MODULE.normalize_chat_channel(body.get("channel"))
        prompt = _GATEWAY_MODULE.build_chat_prompt(
            str(body.get("text") or "")[:500], body.get("history") or [], channel)
        stream = bool(body.get("stream"))
        deadline = float(body.get("deadline_s") or 90)
        started = time.perf_counter()
        cancel = cancel if cancel is not None else {"value": False}
        close_holder = close_holder if close_holder is not None else {}

        def is_cancelled():
            # A deadline is a timeout. It is not a cancellation requested by the user.
            return bool(cancel["value"])

        chunks = self.chunk_source(
            prompt, stream=stream, timeout=max(deadline, 90),
            is_cancelled=is_cancelled, close_holder=close_holder)
        result = run_generation(chunks, authorized=True, deadline_s=deadline, on_token=on_token)
        result["channel"] = channel or "telegram"
        result["upstream_closed"] = bool(close_holder.get("closed"))
        result["close_s"] = close_holder.get("close_s")
        result["deadline_exceeded"] = (time.perf_counter() - started) > deadline
        if close_holder.get("reason"):
            result["reason"] = close_holder["reason"]
        if channel == "desktop" and result.get("text") and not result["upstream_closed"]:
            result["text"] = _GATEWAY_MODULE.guard_desktop_reply(str(body.get("text") or ""), result["text"])
        return result


def end_state(*, cancel_value: bool, client_broken: bool, close_holder: dict, result: dict) -> dict:
    """Separate a user cancellation from a timeout, a stall, and a finished reply."""
    reason = (close_holder or {}).get("reason")
    has_text = bool((result or {}).get("text"))
    if client_broken:
        return {"state": "CANCELLED", "reason": "CLIENT_DISCONNECT", "partial": True}
    if cancel_value:
        return {"state": "CANCELLED", "reason": reason or "USER_CANCEL", "partial": True}
    if reason == "PARSE_ERROR":
        return {"state": "ERROR", "reason": "PARSE_ERROR", "partial": True}
    if reason in {"UPSTREAM_STALL", "DEADLINE"}:
        return {"state": "TIMEOUT", "reason": reason, "partial": True}
    if not has_text:
        code = (result or {}).get("error") or "EMPTY_MODEL_RESPONSE"
        return {"state": "ERROR", "reason": code, "partial": False}
    return {"state": "COMPLETED", "reason": "MODEL_DONE", "partial": False}


def make_handler(trial: StreamTrial, bound_port: int):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            trial.log.write(f"{self.address_string()} {fmt % args}\n")
            trial.log.flush()

        def _json(self, status, payload):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path != "/v1/jarvis/health":
                self._json(404, {"ok": False})
                return
            reachable = False
            try:
                reachable = bool(_GATEWAY_MODULE.ollama_worker.is_ollama_reachable(timeout=2))
            except Exception:  # noqa: BLE001 - health must answer even if the probe fails
                reachable = False
            self._json(200, {"ok": True, "ollama_reachable": reachable, "port": bound_port})

        def do_POST(self):
            if self.path != "/v1/jarvis/chat":
                self._json(404, {"ok": False})
                return
            if not trial.authorized(self.headers.get("Authorization", "")):
                self._json(401, {"ok": False, "error": "UNAUTHORIZED"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            state = {"headers": False, "broken": False}
            cancel = {"value": False}
            close_holder = {"closed": False, "close_s": None}
            streaming = bool(body.get("stream"))

            def on_token(chunk):
                if not streaming or state["broken"] or cancel["value"]:
                    return
                try:
                    if not state["headers"]:
                        self.send_response(200)
                        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                        self.end_headers()
                        state["headers"] = True
                    line = json.dumps({"token": chunk, "done": False}, ensure_ascii=False) + "\n"
                    self.wfile.write(line.encode("utf-8"))
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                    state["broken"] = True
                    cancel["value"] = True

            result = trial.handle(body, on_token, cancel=cancel, close_holder=close_holder)
            ending = end_state(
                cancel_value=bool(cancel["value"]), client_broken=bool(state["broken"]),
                close_holder=close_holder, result=result)
            if ending["state"] != "COMPLETED":
                trial.log.write(
                    "stream_end "
                    f"state={ending['state']} reason={ending['reason']} "
                    f"closed={bool(close_holder.get('closed'))} "
                    f"close_s={close_holder.get('close_s')} "
                    f"client_broken={state['broken']}\n")
                trial.log.flush()
                if state["headers"] and not state["broken"]:
                    try:
                        done = json.dumps({
                            "token": "", "done": True, "state": ending["state"],
                            "partial": ending["partial"], "reason": ending["reason"],
                        }) + "\n"
                        self.wfile.write(done.encode("utf-8"))
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                        pass
                elif not state["headers"]:
                    status = 504 if ending["state"] == "TIMEOUT" else 502
                    self._json(status, {
                        "ok": False, "error": ending["reason"], "drained": False,
                        "upstream_closed": bool(close_holder.get("closed")),
                        "state": ending["state"], "reason": ending["reason"]})
                return
            if not streaming:
                if not result.get("text"):
                    self._json(502, {"ok": False, "error": result.get("error") or "EMPTY_MODEL_RESPONSE",
                                     "drained": False})
                    return
                self._json(200, {"ok": True, "output": {"reply": result["text"]},
                                 "channel": result.get("channel"), "state": "COMPLETED"})
                return
            if not state["headers"]:
                self._json(502, {"ok": False, "error": result.get("error") or "EMPTY_MODEL_RESPONSE",
                                 "drained": False})
                return
            done = json.dumps({
                "token": "", "done": True, "state": "COMPLETED", "partial": False,
                "reason": "MODEL_DONE", "reply": result.get("text") or "",
            }, ensure_ascii=False) + "\n"
            try:
                self.wfile.write(done.encode("utf-8"))
                self.wfile.flush()
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                trial.log.write("upstream_close_requested closed=true client_broken=true\n")
                trial.log.flush()

    return Handler


def port_allowed(port: int, activate_flag: str = "") -> bool:
    """8766 is the isolated trial port. 8765 opens only with the activation flag."""
    if port == ONLY_PORT:
        return True
    return port == 8765 and activate_flag == "1"


def serve(port: int, token: str, *, chunk_source=None, log, activate_flag: str = ""):
    if not port_allowed(port, activate_flag):
        raise RuntimeError("gateway refuses this port")
    if len(token) < 32:
        raise RuntimeError("synthetic token is too short")
    server = ThreadingHTTPServer((HOST, port), make_handler(
        StreamTrial(token, chunk_source=chunk_source, log=log), port))
    log.write(f"listening 127.0.0.1:{port}\n")
    log.flush()
    server.serve_forever()


def main():
    port = int(os.environ.get("NEXUS_TEMP_STREAM_PORT", "0"))
    token = os.environ.get("JV25S_SYNTHETIC_TOKEN", "")
    log_path = os.environ.get("JV25S_LOG", "")
    if not log_path:
        print("log path missing")
        return 2
    with open(log_path, "a", encoding="utf-8") as log:
        try:
            serve(port, token, log=log, activate_flag=os.environ.get("NEXUS_STREAM_ACTIVATE", ""))
        except Exception as exc:  # noqa: BLE001
            log.write(f"startup_failed {type(exc).__name__}\n")
            log.flush()
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
