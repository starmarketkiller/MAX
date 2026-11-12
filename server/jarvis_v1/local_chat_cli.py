"""JV-06 local chat client.

Thin facade over the existing Render client ``ministral_chat.ask_mistral_direct``.
It does not authenticate, route, or call Ollama itself: the Local Inference
Gateway remains the only security boundary. Diagnostic lines store timings
and stable error codes, never the prompt, the reply, or the gateway token.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from jarvis_v1 import ministral_chat

LOCAL_GATEWAY_URL = "http://127.0.0.1:8765"
TOKEN_ENV = "NEXUS_LOCAL_INFERENCE_GATEWAY_TOKEN"
DIAG_KEYS = (
    "ts", "latency_ms", "path", "ok", "error", "gateway_error",
    "http_status", "prompt_chars", "reply_chars",
)

MESSAGES = {
    "EMPTY_TEXT": "Testo vuoto.",
    "GATEWAY_NOT_CONFIGURED": "Gateway locale non configurato.",
    "GATEWAY_HTTP_401": "Autenticazione gateway fallita (401).",
    "GATEWAY_HTTP_403": "Autenticazione gateway fallita (403).",
    "GATEWAY_HTTP_4XX": "Il gateway ha rifiutato la richiesta.",
    "GATEWAY_HTTP_5XX": "Gateway locale temporaneamente non disponibile.",
    "GATEWAY_DNS_ERROR": "Gateway locale non raggiungibile (DNS).",
    "GATEWAY_CONNECT_ERROR": "Gateway locale non raggiungibile.",
    "GATEWAY_TIMEOUT": "Tempo scaduto prima della risposta del modello locale.",
    "OLLAMA_UNREACHABLE": "Ollama locale non raggiungibile.",
    "MODEL_LOADING_TIMEOUT": "Il modello locale non ha finito di caricarsi nel tempo previsto.",
    "GENERATION_TIMEOUT": "La generazione locale ha superato il tempo previsto.",
    "INTERNAL_ERROR": "Errore interno del gateway locale.",
    "GATEWAY_TLS_ERROR": "Connessione TLS al gateway fallita.",
    "MODEL_CALL_FAILED": "Gateway raggiunto, ma modello locale non disponibile.",
    "EMPTY_MODEL_RESPONSE": "Il modello locale ha restituito una risposta vuota.",
    "GATEWAY_INVALID_RESPONSE": "Risposta gateway non valida.",
    "GATEWAY_REJECTED": "Il gateway ha rifiutato la richiesta.",
    "GATEWAY_EMPTY_REPLY": "Il gateway ha restituito una risposta vuota.",
    "RATE_LIMITED": "Troppe richieste verso il gateway locale. Riprova tra poco.",
    "UNAUTHORIZED": "Autenticazione gateway fallita.",
}


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_env_file() -> Path:
    return repo_root() / "LocalBridge" / ".env"


def default_diag_path() -> Path:
    return repo_root() / "LocalBridge" / "jv01_chat_diag.jsonl"


def _env_value(env_file: Path, name: str) -> str:
    if not env_file.is_file():
        return ""
    try:
        lines = env_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        if key.strip() == name:
            return value.strip().strip('"').strip("'")
    return ""


def load_local_gateway_env(env_file: Path | None = None) -> None:
    """Point the existing client at the localhost gateway.

    The token is the same variable the gateway already checks. This function
    only copies it into the client environment; it does not print it and it
    does not implement a second auth check.
    """
    env_file = env_file or default_env_file()
    os.environ.setdefault("JARVIS_MINISTRAL_GATEWAY_URL", LOCAL_GATEWAY_URL)
    if os.environ.get("JARVIS_MINISTRAL_GATEWAY_TOKEN"):
        return
    token = os.environ.get(TOKEN_ENV, "") or _env_value(env_file, TOKEN_ENV)
    if token:
        os.environ["JARVIS_MINISTRAL_GATEWAY_TOKEN"] = token


def explain(result: dict) -> str:
    specific = result.get("gateway_error")
    if isinstance(specific, str) and specific in MESSAGES:
        return MESSAGES[specific]
    code = result.get("error")
    if isinstance(code, str) and code in MESSAGES:
        return MESSAGES[code]
    return "Chat locale non disponibile."


def diag_record(result: dict, *, prompt_chars: int, reply_chars: int) -> dict:
    error = result.get("error")
    gateway_error = result.get("gateway_error")
    record = {
        "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
        "latency_ms": result.get("latency_ms"),
        "path": "gateway",
        "ok": bool(result.get("ok")),
        "error": error if isinstance(error, str) else None,
        "gateway_error": gateway_error if isinstance(gateway_error, str) else None,
        "http_status": result.get("http_status"),
        "prompt_chars": int(prompt_chars),
        "reply_chars": int(reply_chars),
    }
    return {key: record[key] for key in DIAG_KEYS}


def append_diag(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(diag_record_from_mapping(record), ensure_ascii=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def diag_record_from_mapping(record: dict) -> dict:
    """Drop anything outside the diagnostic allowlist, including text."""
    safe = {}
    for key in DIAG_KEYS:
        if key in record:
            safe[key] = record[key]
    return safe


def run_turn(text: str, *, timeout: float | None = None, diag_path: Path | None = None,
             ask=ministral_chat.ask_mistral_direct) -> dict:
    prompt = text or ""
    prompt_chars = len(prompt)
    if not prompt.strip():
        result = {"ok": False, "error": "EMPTY_TEXT", "latency_ms": 0}
    else:
        result = ask(prompt, [], timeout=timeout)
    reply = result.get("reply") if result.get("ok") else ""
    reply_chars = len(reply) if isinstance(reply, str) else 0
    record = diag_record(result, prompt_chars=prompt_chars, reply_chars=reply_chars)
    if diag_path is not None:
        append_diag(diag_path, record)
    return {**result, "diag": record}
