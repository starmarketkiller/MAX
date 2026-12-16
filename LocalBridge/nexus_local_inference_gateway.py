#!/usr/bin/env python3
"""NEXUS Local Inference Gateway V1.

The ONLY thing Render is ever allowed to reach over the authenticated tunnel.
Ollama itself stays bound to 127.0.0.1 and is never exposed directly - this
process is the security boundary JARVIS_MINISTRAL_ROUTER_V1's design requires
between Render/Jarvis and the local model:

    Render/Jarvis -> HTTPS authenticated tunnel -> this gateway -> 127.0.0.1:11434

It exposes exactly two routes:
  POST /v1/jarvis/interpret  - the only cognitive-router operation
  GET  /v1/jarvis/health     - liveness probe, no auth required

By construction this module imports NOTHING capable of a mutation: no
TaskQueue, no Orchestrator, no EventLedger, no shell, no filesystem writes
beyond reading the bounded output schema already checked into contracts/.
A request here can, at most, ask Ollama a question and get back a single
JSON object that is schema-validated before it ever leaves this process.

TELEGRAM_MISTRAL_DIRECT_MODE_V1 (2026-10-06) adds a third route:
  POST /v1/jarvis/chat - free-form chat, no forced output schema (unlike
  /interpret, which always forces a structured router decision). Same
  security boundary (auth, rate limit, size limit, localhost-only Ollama),
  same ollama_worker.call_local_model() - just json_mode=False and a
  different, much shorter system prompt. Still never mutates anything: the
  reply text is the only thing returned, nothing is written to disk here.

FLOOR_WORKFLOW_V1 adds:
  POST /v1/jarvis/complete - one JSON completion for an already-built prompt.
  The caller validates the text. This route does not apply the router schema
  and does not write a queue, ledger, or file.
"""
from __future__ import annotations

import hmac
import json
import os
import sys
import threading
import time
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
ORCH = SERVER / "orchestrator_v1"
for entry in (SERVER, ORCH):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

from orchestrator_v1.core import ollama_worker  # noqa: E402
from orchestrator_v1.nxs_schema_validator import validate  # noqa: E402

OUTPUT_SCHEMA_PATH = ROOT / "contracts" / "jarvis-ministral-router-output.schema.json"
OUTPUT_SCHEMA = json.loads(OUTPUT_SCHEMA_PATH.read_text(encoding="utf-8"))

DEFAULT_PORT = int(os.environ.get("NEXUS_LOCAL_INFERENCE_GATEWAY_PORT", "8765"))
MAX_REQUEST_BYTES = int(os.environ.get("NEXUS_LOCAL_INFERENCE_GATEWAY_MAX_BYTES", "32768"))
MAX_TEXT_LENGTH = 4000
RATE_LIMIT_PER_MINUTE = int(os.environ.get("NEXUS_LOCAL_INFERENCE_GATEWAY_RATE_LIMIT", "30"))
#: Single-number budget kept for /interpret. Chat uses the split budgets below.
DEFAULT_TIMEOUT_SECONDS = int(os.environ.get("NEXUS_LOCAL_INFERENCE_GATEWAY_TIMEOUT_SECONDS", "60"))
#: Misure del ramo local-coding (T04, modello installato): avvio a freddo 11,98 s, a caldo 0,72 s, margine 18 s -> budget minimo 30 s.
#: DEFAULT_TIMEOUT_SECONDS del candidato (JV-07) resta piu' ampio e non viene ridotto.
MEASURED_COLD_START_SECONDS = 11.98
MEASURED_WARM_SECONDS = 0.72
COLD_START_MARGIN_SECONDS = 18
MODEL_BUDGET_SECONDS = 30
SERVICE_NAME = "nexus-local-inference-gateway"

#: Model-read budget for /v1/jarvis/chat only. JV-06 measured ministral-3:3b
#: cold loads of 53–60s on this PC, with one request cut off at 60s. 90s covers
#: that load. Warm calls return as soon as the model does.
CHAT_READ_TIMEOUT_SECONDS = int(os.environ.get(
    "NEXUS_LOCAL_INFERENCE_CHAT_READ_TIMEOUT_SECONDS", "90"))
CONNECT_TIMEOUT_SECONDS = float(os.environ.get(
    "NEXUS_LOCAL_INFERENCE_GATEWAY_CONNECT_TIMEOUT_SECONDS", "5"))

SYSTEM_PROMPT = """Sei il motore di interpretazione di Jarvis, un assistente NEXUS via Telegram.
Il tuo UNICO compito e' interpretare il messaggio dell'utente e produrre UN oggetto
JSON secondo lo schema sotto. Non esegui azioni, non scrivi codice, non muti nulla:
produci solo un'interpretazione strutturata che un sistema deterministico validera'
ed eseguira'.

REGOLE INDEROGABILI:
- Rispondi SOLO con JSON valido, nessun testo prima o dopo.
- "referenced_task_id" deve essere uno dei task_id elencati in candidate_task_ids del
  contesto, oppure null. Non inventare MAI un task_id che non e' nella lista.
- Se non sei sicuro dell'intento o del task a cui si riferisce, metti
  needs_clarification=true e scrivi una domanda breve in clarification_question.
- "confidence" riflette quanto sei sicuro, onestamente - non gonfiarla.
- "risk_level" e' solo una tua stima informativa: NON decide se un'azione e' permessa,
  le policy di sicurezza reali sono altrove, fuori dal tuo controllo.
- "recommended_action" e "skill", se li usi, devono essere una parola o due,
  MAI una frase.

"intent" DEVE essere ESATTAMENTE uno di questi valori (nessun altro e' valido):
QUERY, TASK_REQUEST, APPROVAL, REJECTION, COMMAND, FOLLOW_UP,
NOTIFICATION_PREFERENCE, PROVIDER_PREFERENCE, EXECUTIVE_APPROVAL_REFERENCE,
GOAL_TO_TASK, EXECUTIVE_INTENT, STATE_QUERY, UNKNOWN

"risk_level" DEVE essere ESATTAMENTE uno di: LOW, MEDIUM, HIGH, UNKNOWN

Rispondi con un oggetto JSON con esattamente questi campi: intent, goal, confidence,
referenced_task_id, recommended_action, target_agent, skill, provider_preference,
needs_clarification, clarification_question, risk_level, reason_summary."""


def build_prompt(text: str, context_packet: dict) -> str:
    return (f"{SYSTEM_PROMPT}\n\nCONTESTO (JSON):\n"
            f"{json.dumps(context_packet, ensure_ascii=False)}\n\n"
            f"MESSAGGIO UTENTE: {json.dumps(text, ensure_ascii=False)}")


CHAT_SYSTEM_PROMPT = """Sei Mistral, un assistente locale accessibile direttamente via Telegram (modalita'
diretta, distinta da Jarvis). Rispondi in linguaggio naturale, in italiano salvo richiesta diversa,
in modo conciso e diretto. Non esegui azioni, non hai accesso a file o task reali in questa modalita' -
se l'utente ti chiede di fare qualcosa che richiede accesso a dati/file/task reali, dillo chiaramente
invece di inventare una risposta plausibile."""

JARVIS_DESKTOP_CHAT_PROMPT = """Sei Jarvis. Se ti chiedono come ti chiami, la prima frase contiene la parola Jarvis.
Il motore che genera queste frasi e' ministral-3:3b, sul computer locale. Nominalo solo se ti chiedono il motore tecnico.
Rispondi in italiano, in modo breve e legato alla domanda.
Non dire di chiamarti Mistral e non dire di essere un assistente Telegram.

Profilo: preferenze, obiettivi, strumenti e progetti sono UNKNOWN. Non ricavarli dalla conversazione e non dire di averli salvati.

Funzioni di questa finestra:
- conversazione locale;
- cronologia di questa sessione;
- indicatore di collegamento;
- consultazione in sola lettura dello stato NEXUS, solo quando questo messaggio contiene un blocco DATI DEL PROGRAMMA;
- compilazione manuale del profilo da parte dell'utente;
- promemoria, note o task locali solo se il programma dice di averli gia' eseguiti.

Sperimentali, non pronte: handoff sintetico, task salvate solo come file locale, funzioni ancora in collaudo.
Non operative: voce, avvio automatico, agenti reali, dispatcher produttivo, Telegram da questa finestra, cloud, trading, deploy, iPhone.

Senza un blocco DATI DEL PROGRAMMA, lo stato NEXUS e' UNKNOWN. Non copiare le definizioni come se fossero lo stato di oggi. QUEUE_ABSENT significa soltanto che il file della coda manca: non e' una missione fallita. REPORT_ABSENT significa che un rapporto manca: non e' un risultato negativo. Non inventare stati, percentuali, risultati o autorizzazioni. Il livello di autonomia 2 non autorizza un'azione."""

CHAT_MAX_HISTORY_TURNS = 12  # difesa in profondita' - il chiamante (Render) e' gia' responsabile
                            # di limitare la finestra inviata, ma questo gateway non si fida
                            # ciecamente di un body arbitrario


def normalize_chat_channel(value):
    """Only the exact desktop channel selects the Jarvis prompt. It grants nothing."""
    return "desktop" if value == "desktop" else None


def chat_fields(body: dict):
    """Text, history and the normalized channel. system, prompt and profile are ignored."""
    return body.get("text"), body.get("history"), normalize_chat_channel(body.get("channel"))


def build_chat_prompt(text: str, history: list, channel=None) -> str:
    desktop = normalize_chat_channel(channel) == "desktop"
    system = JARVIS_DESKTOP_CHAT_PROMPT if desktop else CHAT_SYSTEM_PROMPT
    assistant = "Jarvis" if desktop else "Mistral"
    bounded = [h for h in (history or []) if isinstance(h, dict)][-CHAT_MAX_HISTORY_TURNS:]
    lines = [system, ""]
    for turn in bounded:
        role = "Utente" if turn.get("role") == "user" else assistant
        lines.append(f"{role}: {str(turn.get('text') or '')[:MAX_TEXT_LENGTH]}")
    lines.append(f"Utente: {text}")
    lines.append(f"{assistant}:")
    return "\n".join(lines)


def prepare_model(explicit=None):
    """Process-local selection. An unknown override is refused, never replaced."""
    model, error = ollama_worker.resolve_model(explicit or ollama_worker.DEFAULT_MODEL)
    if error or not model:
        return {"ok": False, "error": error or "MODEL_NOT_SELECTED", "status": 409}
    return {"ok": True, "model": model}


def _model_failure(call):
    error = str(call.get("error") or "MODEL_CALL_FAILED")
    if error.startswith("MODEL_NOT_INSTALLED"):
        return {"ok": False, "error": error, "status": 409}
    deferred = _lease_deferral(error)
    if deferred is not None:
        # Rinvio deliberato (missione pesante in corso, MASTER-UNIFICATION-01; TC-01: anche RAM insufficiente/non misurabile e modello in uso
        # da un'altra missione NEXUS): NON e' un guasto del modello. 503 = riprovare dopo; il chiamante non deve contarlo come modello rotto.
        return deferred
    return {"ok": False, "error": f"MODEL_CALL_FAILED: {error}", "status": 502}


_UNREACHABLE_MARKERS = (
    "connection refused",
    "actively refused",
    "failed to establish a new connection",
    "winerror 10061",
    "errno 111",
    "connection aborted",
    "connection reset",
    "rifiuto persistente",
    "impossibile stabilire la connessione",
)


def classify_chat_failure(error_text, *, probe_reachable, probe_resident):
    """Map a worker error onto a stable code. Probes run only when the text
    alone cannot tell a dead Ollama from a slow load or a slow generation.
    The returned code never includes the worker's free-form message."""
    text = (error_text or "").lower()
    timed_out = "timed out" in text or "timeout" in text
    # A read deadline can abort the socket and mention "connection aborted".
    # That is still a read timeout. Connect failures are the ones with no read.
    read_timeout = timed_out and ("read" in text or "connect" not in text)
    if timed_out and not read_timeout:
        return "OLLAMA_UNREACHABLE"
    if read_timeout:
        try:
            resident = bool(probe_resident())
        except Exception:  # noqa: BLE001 - classification must not raise
            resident = False
        if resident:
            return "GENERATION_TIMEOUT"
        try:
            reachable = probe_reachable()
        except Exception:  # noqa: BLE001
            reachable = None
        if reachable is False:
            return "OLLAMA_UNREACHABLE"
        return "MODEL_LOADING_TIMEOUT"
    if any(marker in text for marker in _UNREACHABLE_MARKERS):
        return "OLLAMA_UNREACHABLE"
    try:
        reachable = probe_reachable()
    except Exception:  # noqa: BLE001
        reachable = None
    if reachable is False:
        return "OLLAMA_UNREACHABLE"
    return "MODEL_CALL_FAILED"


def _model_resident(model_name):
    url = f"http://{ollama_worker.OLLAMA_HOST}:{ollama_worker.OLLAMA_PORT}/api/ps"
    try:
        with urllib.request.urlopen(url, timeout=2) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception:  # noqa: BLE001
        return False
    for item in payload.get("models") or []:
        if isinstance(item, dict) and item.get("name") == model_name and (item.get("size") or 0) > 0:
            return True
    return False


def _lease_deferral(error):
    """A resource lease is retryable. It is not a broken model."""
    text = str(error or "")
    if text.startswith(("RESOURCE_LEASED_", "LEASE_OWNER_UNVERIFIABLE_", "LEASE_LEGACY_", "LEASE_UNREADABLE")):   # decisione C: ogni diniego del lease e' un rinvio
        return {"ok": False, "error": text, "status": 503}
    if ollama_worker.is_admission_denial(text):      # TC-01: Resource Governor (RAM, stato illeggibile) e uso esclusivo del modello = stesso rinvio
        return {"ok": False, "error": text, "status": 503}
    return None


def guard_desktop_reply(question: str, reply: str) -> str:
    """Correct two replies the small model does not keep stable.

    The channel does not grant any action. This only replaces the visible sentence.
    """
    folded = (question or "").casefold()
    if _asks_unverified_state(folded):
        return ("UNKNOWN. In questa richiesta il programma non ha fornito dati NEXUS. "
                "Uno stato mancante non è una missione fallita né un risultato negativo.")
    if _asks_identity(folded) and "jarvis" not in (reply or "").casefold():
        return "Sono Jarvis. Il motore locale che scrive le frasi è ministral-3:3b."
    return reply


def _asks_identity(text: str) -> bool:
    return any(part in text for part in ("come ti chiami", "chi sei", "come ti presenti"))


def _asks_unverified_state(text: str) -> bool:
    asks_state = any(part in text for part in ("stato", "coda", "queue"))
    about_nexus = any(part in text for part in ("nexus", "coda", "queue", "mission"))
    return asks_state and about_nexus


def chat(text, history, *, channel=None, model=None, timeout=None, call_local_model=None,
         probe_reachable=None, probe_resident=None):
    """Pure core logic, no HTTP - mirrors interpret() but free-form: no
    forced JSON schema, no candidate_task_ids validation (this mode never
    references a task). Returns {"ok": True, "output": {"reply": "<text>"}}
    or {"ok": False, "error": "<reason>", "status": <http status>} - never
    raises."""
    call_local_model = call_local_model or ollama_worker.call_local_model
    text = (text or "")[:MAX_TEXT_LENGTH]
    if not text.strip():
        return {"ok": False, "error": "EMPTY_TEXT", "status": 400}
    prompt = build_chat_prompt(text, history, normalize_chat_channel(channel))
    budget = timeout if timeout is not None else CHAT_READ_TIMEOUT_SECONDS
    request_timeout = budget if isinstance(budget, tuple) else (CONNECT_TIMEOUT_SECONDS, budget)
    selected = prepare_model(model)
    if not selected["ok"]:
        return selected
    model_name = selected["model"]
    probe_reachable = probe_reachable or (lambda: ollama_worker.is_ollama_reachable(timeout=2))
    probe_resident = probe_resident or (lambda: _model_resident(model_name))
    try:
        call = call_local_model(prompt, model=model_name,
                                timeout=request_timeout,
                                json_mode=False, ensure_single_resident=False)
    except Exception:  # noqa: BLE001 - never leak an unhandled error or the prompt
        return {"ok": False, "error": "INTERNAL_ERROR", "status": 502}
    if not call.get("success"):
        if str(call.get("error") or "").startswith("MODEL_NOT_INSTALLED"):
            return _model_failure(call)
        deferred = _lease_deferral(call.get("error"))
        if deferred:
            return deferred
        code = classify_chat_failure(str(call.get("error") or ""),
                                     probe_reachable=probe_reachable,
                                     probe_resident=probe_resident)
        return {"ok": False, "error": code, "status": 502}
    reply = (call.get("response_text") or "").strip()
    if not reply:
        return {"ok": False, "error": "EMPTY_MODEL_RESPONSE", "status": 502}
    if normalize_chat_channel(channel) == "desktop":
        reply = guard_desktop_reply(text, reply)
    return {"ok": True, "output": {"reply": reply}}


def complete(prompt, *, model=None, timeout=None, call_local_model=None):
    """JSON completion for a prompt the caller already built.

    Unlike interpret(), the text is not checked against the router schema.
    Unlike chat(), json_mode is on. Nothing is written here.
    """
    call_local_model = call_local_model or ollama_worker.call_local_model
    prompt = str(prompt or "")
    if not prompt.strip():
        return {"ok": False, "error": "EMPTY_PROMPT", "status": 400}
    if len(prompt) > 48000:
        return {"ok": False, "error": "PROMPT_TOO_LARGE", "status": 413}
    try:
        bounded = DEFAULT_TIMEOUT_SECONDS if timeout is None else max(1, min(int(timeout), 60))
    except (TypeError, ValueError):
        return {"ok": False, "error": "INVALID_TIMEOUT", "status": 400}
    try:
        call = call_local_model(prompt, model=model or ollama_worker.DEFAULT_MODEL,
                                timeout=bounded, json_mode=True, ensure_single_resident=False)
    except Exception as exc:  # noqa: BLE001 - never leak an unhandled error to the caller
        return {"ok": False, "error": f"MODEL_CALL_FAILED: {type(exc).__name__}", "status": 502}
    if not call.get("success"):
        return {"ok": False, "error": f"MODEL_CALL_FAILED: {call.get('error')}", "status": 502}
    text = (call.get("response_text") or "").strip()
    if not text:
        return {"ok": False, "error": "EMPTY_MODEL_RESPONSE", "status": 502}
    return {"ok": True, "output": {"text": text}}


def interpret(text, context_packet, *, model=None, timeout=None, call_local_model=None):
    """Pure core logic, no HTTP - directly unit-testable. Returns
    {"ok": True, "output": {...}} on a validated, in-bounds interpretation,
    or {"ok": False, "error": "<reason>", "status": <http status to use>}
    for every failure mode (timeout, unreachable, malformed, invented
    task_id, schema violation) - never raises.

    call_local_model resolves to ollama_worker.call_local_model LOOKED UP AT
    CALL TIME (not bound as a default-argument value) so a test that
    monkeypatches ollama_worker.call_local_model also affects the real
    do_POST path, which never passes an explicit override."""
    call_local_model = call_local_model or ollama_worker.call_local_model
    text = (text or "")[:MAX_TEXT_LENGTH]
    context_packet = context_packet if isinstance(context_packet, dict) else {}
    candidate_ids = set(context_packet.get("candidate_task_ids") or [])
    selected = prepare_model(model)
    if not selected["ok"]:
        return selected
    prompt = build_prompt(text, context_packet)
    try:
        call = call_local_model(prompt, model=selected["model"],
                                timeout=timeout or DEFAULT_TIMEOUT_SECONDS,
                                json_mode=True, ensure_single_resident=False)
    except Exception as exc:  # noqa: BLE001 - never leak an unhandled error to the caller
        return {"ok": False, "error": f"MODEL_CALL_FAILED: {type(exc).__name__}", "status": 502}
    if not call.get("success"):
        deferred = _lease_deferral(call.get("error"))
        if deferred:
            return deferred
        return _model_failure(call)
    parsed = ollama_worker.try_parse_json(call.get("response_text") or "")
    if not isinstance(parsed, dict):
        return {"ok": False, "error": "OUTPUT_NOT_JSON_OBJECT", "status": 422}
    errors = validate(parsed, OUTPUT_SCHEMA)
    if errors:
        return {"ok": False, "error": f"SCHEMA_INVALID: {errors[:3]}", "status": 422}
    referenced = parsed.get("referenced_task_id")
    if referenced is not None and referenced not in candidate_ids:
        return {"ok": False, "error": "REFERENCED_TASK_ID_NOT_IN_CANDIDATES", "status": 422}
    return {"ok": True, "output": parsed}


class _RateLimiter:
    def __init__(self, per_minute):
        self.per_minute = per_minute
        self._hits: deque = deque()

    def allow(self):
        now = time.time()
        while self._hits and now - self._hits[0] > 60:
            self._hits.popleft()
        if len(self._hits) >= self.per_minute:
            return False
        self._hits.append(now)
        return True


_rate_limiter = _RateLimiter(RATE_LIMIT_PER_MINUTE)


def _check_auth(auth_header, expected_token):
    if not expected_token:
        return False
    if not auth_header or not auth_header.startswith("Bearer "):
        return False
    return hmac.compare_digest(auth_header[len("Bearer "):], expected_token)


class GatewayHandler(BaseHTTPRequestHandler):
    server_version = "NexusLocalInferenceGateway/1"
    protocol_version = "HTTP/1.1"
    auth_token = None  # set by run()

    def log_message(self, fmt, *args):  # noqa: A003 - stdlib signature
        # Never log headers/body (carries the auth token and user text) -
        # only method/path/status, same discipline as the bridge's _log().
        sys.stderr.write(f"[gateway] {self.address_string()} {fmt % args}\n")

    def _json(self, status, payload):
        # Always close after responding: several early-return paths below
        # (unknown path, bad auth, rate limit, oversized) deliberately never
        # read the request body, which would otherwise leave unread bytes on
        # a persistent HTTP/1.1 connection for the next handle_one_request()
        # loop to misparse as a new request line. Low request volume, no
        # real cost to closing every time.
        self.close_connection = True
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 - stdlib handler naming
        if self.path != "/v1/jarvis/health":
            self._json(404, {"ok": False, "error": "NOT_FOUND"})
            return
        self._json(200, {
            "ok": True,
            "liveness": True,
            "service": SERVICE_NAME,
            "ollama_reachable": ollama_worker.is_ollama_reachable(timeout=2),
            "inference_verified": False,
        })

    def do_POST(self):  # noqa: N802 - stdlib handler naming
        if self.path not in ("/v1/jarvis/interpret", "/v1/jarvis/chat", "/v1/jarvis/complete"):
            self._json(404, {"ok": False, "error": "NOT_FOUND"})
            return
        if not _check_auth(self.headers.get("Authorization"), self.auth_token):
            self._json(401, {"ok": False, "error": "UNAUTHORIZED"})
            return
        if not _rate_limiter.allow():
            self._json(429, {"ok": False, "error": "RATE_LIMITED"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        limit = 65536 if self.path == "/v1/jarvis/complete" else MAX_REQUEST_BYTES
        if length <= 0 or length > limit:
            self._json(413, {"ok": False, "error": "PAYLOAD_TOO_LARGE"})
            return
        raw = self.rfile.read(length)
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            self._json(400, {"ok": False, "error": "INVALID_JSON"})
            return
        if not isinstance(body, dict):
            self._json(400, {"ok": False, "error": "INVALID_BODY"})
            return
        if self.path == "/v1/jarvis/chat":
            text, history, channel = chat_fields(body)
            result = chat(text, history, channel=channel)
        elif self.path == "/v1/jarvis/complete":
            result = complete(body.get("prompt"), timeout=body.get("timeout"))
        else:
            result = interpret(body.get("text"), body.get("context_packet"))
        if result["ok"]:
            self._json(200, {"ok": True, "output": result["output"]})
        else:
            self._json(result.get("status", 502), {"ok": False, "error": result["error"]})


def _warmup_model():
    """Warm the process-selected model once. "ok" requires a non-empty reply.

    A missing model, a timeout, an error, or an empty body is "failed".
    This never blocks the listening socket and never retries.
    """
    try:
        selected = prepare_model(None)
        if not selected["ok"]:
            print(f"[gateway] warmup failed ({selected['error']})", flush=True)
            return
        result = ollama_worker.call_local_model(
            "ciao", model=selected["model"], timeout=DEFAULT_TIMEOUT_SECONDS,
            json_mode=False, ensure_single_resident=False)
        reply = (result.get("response_text") or "").strip()
        if result.get("success") and reply:
            print(f"[gateway] warmup ok ({result.get('wall_seconds')}s)", flush=True)
        else:
            print(f"[gateway] warmup failed ({result.get('error') or 'EMPTY_MODEL_RESPONSE'})",
                  flush=True)
    except Exception as exc:  # noqa: BLE001 - warmup is best-effort, never fatal
        print(f"[gateway] warmup failed ({type(exc).__name__})", flush=True)


def run(port=None):
    token = os.environ.get("NEXUS_LOCAL_INFERENCE_GATEWAY_TOKEN", "")
    if len(token) < 32:
        raise ValueError("NEXUS_LOCAL_INFERENCE_GATEWAY_TOKEN must contain at least 32 characters")
    GatewayHandler.auth_token = token
    server = ThreadingHTTPServer(("127.0.0.1", port or DEFAULT_PORT), GatewayHandler)
    print(f"[gateway] listening on 127.0.0.1:{port or DEFAULT_PORT} "
          f"(expose only via an authenticated tunnel, never directly)", flush=True)
    threading.Thread(target=_warmup_model, daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    run()
