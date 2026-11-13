"""Temporary streaming gateway for JV-25. It binds only to 127.0.0.1:8766.

The process on port 8765 is never started or stopped here. Ollama is called
with the resident model and is not reconfigured.
"""
from __future__ import annotations

import hmac
import importlib.util
import json
import os
import time
import urllib.request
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


def ollama_chunks(prompt: str, *, stream: bool, timeout: float):
    payload = {"model": MODEL, "prompt": prompt, "stream": stream, "options": {"num_ctx": 8192}}
    request = urllib.request.Request(
        OLLAMA_URL, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if not stream:
            body = json.loads(response.read().decode("utf-8"))
            text = body.get("response") or ""
            if text:
                yield text
            return
        for line in response:
            if not line.strip():
                continue
            item = json.loads(line.decode("utf-8"))
            piece = item.get("response") or ""
            if piece:
                yield piece
            if item.get("done"):
                return


def run_generation(chunks, *, authorized: bool, deadline_s: float, on_token, clock=None):
    """Forward tokens until the deadline, then keep reading the model."""
    clock = clock or time.perf_counter
    started = clock()
    timed_out = {"value": False}

    def emit(chunk):
        if clock() - started > deadline_s:
            timed_out["value"] = True
            return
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

    def handle(self, body: dict, on_token):
        prompt = _GATEWAY_MODULE.build_chat_prompt(
            str(body.get("text") or "")[:500], body.get("history") or [], "desktop")
        stream = bool(body.get("stream"))
        deadline = float(body.get("deadline_s") or 90)
        chunks = self.chunk_source(prompt, stream=stream, timeout=max(deadline, 90))
        return run_generation(chunks, authorized=True, deadline_s=deadline, on_token=on_token)


def make_handler(trial: StreamTrial):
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
            self._json(200, {"ok": True, "temporary": True, "port": ONLY_PORT})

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

            def on_token(chunk):
                if state["broken"]:
                    return
                try:
                    if not state["headers"]:
                        self.send_response(200)
                        self.send_header("Content-Type", "text/plain; charset=utf-8")
                        self.end_headers()
                        state["headers"] = True
                    self.wfile.write(chunk.encode("utf-8"))
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
                    state["broken"] = True

            result = trial.handle(body, on_token)
            if state["broken"]:
                trial.log.write("client_closed_generation_drained\n")
                trial.log.flush()
                return
            if not state["headers"]:
                error = "TIMEOUT" if result.get("timed_out") else (result.get("error") or "EMPTY_MODEL_RESPONSE")
                self._json(504 if error == "TIMEOUT" else 502, {
                    "ok": False, "error": error, "drained": bool(result.get("started"))})
                return

    return Handler


def serve(port: int, token: str, *, chunk_source=None, log):
    if port != ONLY_PORT:
        raise RuntimeError("temporary gateway refuses every port except 8766")
    if len(token) < 32:
        raise RuntimeError("synthetic token is too short")
    server = ThreadingHTTPServer((HOST, port), make_handler(StreamTrial(token, chunk_source=chunk_source, log=log)))
    log.write("listening 127.0.0.1:8766\n")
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
            serve(port, token, log=log)
        except Exception as exc:  # noqa: BLE001
            log.write(f"startup_failed {type(exc).__name__}\n")
            log.flush()
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
