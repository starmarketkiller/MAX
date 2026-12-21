"""Jarvis Mobile (MINIMUM-AUTONOMY-01): authenticated HTTPS PWA server for the owner's iPhone on the private LAN.

Never exposes Ollama, the desktop gateway, a terminal, an admin API or the filesystem. Every /api route except
/api/session and /api/login needs an owner session cookie (HttpOnly, Secure, SameSite=Strict). Every POST also
needs the X-Jarvis-Request header and a same-origin Origin. Proposals, approvals and execution are distinct:
a goal is only PROPOSED; approval moves it to the queue; only the loop executes, inside the confinement gates.
"""
import argparse
import datetime
import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from orchestrator_v1.core import ollama_worker as ow

from . import agents, auth, common, delegation, knowledge, loop, messages, pcstatus

VERSION = "jarvis-mobile 2.3.0 (delegated-autonomy-01, no generated code loaded)"
PRIVATE_ACCESS_FILE = "mobile_private_access.json"
STEP_UP_S = 900          # actions that change what runs need a session opened in the last 15 minutes (STOP never does)
EXPOSURE_FILE = "mobile_exposure_authorization.json"
PWA_DIR = common.PACKAGE_DIR / "pwa"
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/index.html": ("index.html", "text/html; charset=utf-8"),
          "/app.js": ("app.js", "application/javascript; charset=utf-8"), "/app.css": ("app.css", "text/css; charset=utf-8"),
          "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
          "/icon-180.png": ("icon-180.png", "image/png"), "/icon-512.png": ("icon-512.png", "image/png")}
COOKIE = "jarvis_session"
MAX_BODY = 16384
CHAT_MODEL = os.environ.get("NEXUS_MOBILE_CHAT_MODEL", "ministral-3:3b")
_loop_proc = {"p": None}
_chat_lock = threading.Lock()


# ------------------------------------------------------------------ runtime isolation (MINIMUM-AUTONOMY-02, P0)
# The operational server NEVER imports workforce-generated code (jarvis_v1.minimum.generated = CANDIDATE). It uses its own
# reviewed helpers below. Candidate functions become usable only through a future explicit, owner/VEGETA-approved
# promotion into a separate qualified package; there is no automatic promotion. Tests assert this by AST and at runtime.
import math as _math
import re as _re
import unicodedata as _ud


def candidate_functions():
    """Read-only listing of candidate files (name + sha256 prefix). Nothing is imported or executed."""
    import hashlib
    gen = common.PACKAGE_DIR / "generated"
    out = []
    for p in sorted(gen.glob("*.py")) if gen.is_dir() else []:
        if p.name != "__init__.py":
            out.append({"module": p.stem, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()[:16], "status": "CANDIDATE_NOT_LOADED"})
    return out


def fmt_duration(seconds):
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or (isinstance(seconds, float) and _math.isnan(seconds)) or seconds < 0:
        return "\u2014"
    s = int(round(seconds))
    parts = [(s // 86400, "g"), ((s % 86400) // 3600, "h"), ((s % 3600) // 60, "min"), (s % 60, "s")]
    for i, (v, u) in enumerate(parts):
        if v:
            return "%d %s" % (v, u) + (" %d %s" % parts[i + 1] if i + 1 < 4 and parts[i + 1][0] else "")
    return "0 s"


def human_bytes(n):
    if isinstance(n, bool) or not isinstance(n, (int, float)) or n < 0:
        return "\u2014"
    if n < 1024:
        return "%d B" % n
    v = float(n)
    for u in ("KB", "MB", "GB", "TB"):
        v /= 1024
        if v < 1024 or u == "TB":
            break
    t = "%.1f" % v
    return (t[:-2] if t.endswith(".0") else t).replace(".", ",") + " " + u


def clean_text(t, max_len=2000):
    if not isinstance(t, str):
        raise TypeError
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    t = "".join(ch for ch in t if ch in "\n\t" or _ud.category(ch) != "Cc")
    return _re.sub(r"\n{3,}", "\n\n", t).strip()[:max_len]


def progress(steps):
    total = len(steps)
    done = sum(1 for x in steps if isinstance(x, dict) and x.get("status") == "DONE")
    failed = sum(1 for x in steps if isinstance(x, dict) and x.get("status") == "FAILED")
    return {"total": total, "done": done, "failed": failed, "percent": int(round(100 * done / total)) if total else 0}


def parse_delta(text):
    text = (text or "").lstrip("\ufeff")
    lines = text.splitlines()
    title, rest = None, text
    for i, line in enumerate(lines):
        if line.strip():
            if line.startswith("# "):
                title, rest = line[2:].strip(), "\n".join(lines[i + 1:])
            break
    pat = _re.compile(r"\d{4}-\d{2}-\d{2}")
    d = (pat.search(title) if title else None) or pat.search(rest)
    c = _re.search(r"certified.{0,40}?(\d+)/100", text, _re.I | _re.S)
    return {"title": title, "date": d.group(0) if d else None, "certified": int(c.group(1)) if c else None, "summary": " ".join(rest.split())[:240]}


CAPABILITIES = [
    ("chat", True, "Chat con Jarvis su modello locale (%s), con lo stato reale del PC nel contesto." % CHAT_MODEL),
    ("stato_pc", True, "CPU, RAM, disco, uptime, Ollama, gateway desktop, ciclo e confinamento: letti dal PC."),
    ("missioni", True, "Coda missioni reale (TaskQueue), avanzamento dai checkpoint, esiti ed evidenze."),
    ("agenti", True, "Identita' Agent A, Agent B e Jarvis con ultima attivita' e messaggi con provenienza."),
    ("registro", True, "Lettura dei delta del registro master (sola lettura) e della Knowledge/Failure Memory."),
    ("obiettivi", True, "Inserimento di obiettivi come PROPOSTA; l'esecuzione richiede la tua approvazione."),
    ("approvazioni", True, "Approva o rifiuta le proposte in attesa."),
    ("ciclo", True, "Avvio del ciclo locale su missioni approvate e STOP alla fine del passo corrente."),
    ("obiettivi_liberi_eseguibili", False, "Un obiettivo scritto a mano produce solo un piano proposto: senza test di accettazione approvati non viene eseguito codice."),
    ("codice_agenti_nel_server", False, "Il codice scritto dagli agenti resta candidato: il server non lo importa ne' lo esegue."),
    ("voce", False, "Input e risposta vocale non disponibili in questa versione."),
    ("notifiche_push", False, "Notifiche push non disponibili."),
    ("accesso_fuori_casa", False, "Solo rete Wi-Fi di casa: nessuna rete privata remota configurata (Tailscale non installato)."),
    ("trading", False, "Escluso: Jarvis Mobile non esegue operazioni di trading."),
    ("deploy_spesa", False, "Esclusi: nessun deploy pubblico, nessuna spesa, nessuna API a pagamento."),
]


# ------------------------------------------------------------------ data views
def view_status():
    p = pcstatus.pc()
    s = pcstatus.services()
    p_h = dict(p)
    for k in ("ram_total", "ram_free", "disk_total", "disk_free"):
        if k in p:
            p_h[k + "_h"] = human_bytes(p[k])
    if "uptime_s" in p:
        p_h["uptime_h"] = fmt_duration(p["uptime_s"])
    return {"pc": p_h, "services": s, "server": {"version": VERSION, "candidate_functions": candidate_functions(),
                                                  "generated_code_loaded": False}}


def view_agents():
    cards = []
    msgs = messages.for_mission  # noqa: F841 - documented reuse
    log = common.read_jsonl(messages.log_path())
    for aid in ("agent-a", "agent-b", "jarvis"):
        card = common.read_json(common.state_dir() / "agents" / (aid + ".json"), {}) or dict(agents.IDENTITIES[aid])
        last = [r for r in log if r.get("from") == aid][-3:]
        cards.append({"id": aid, "role": card.get("role"), "model": card.get("model"), "inferences": card.get("inferences", 0),
                      "last_active_at": card.get("last_active_at"),
                      "last_messages": [{"kind": r["kind"], "mission": r["mission_id"], "at": r["at"], "to": r["to"], "sha": r["content_sha256"][:12]} for r in last]})
    return {"agents": cards, "message_chain": messages.verify_chain()}


def _mission_row(r):
    cp = common.read_json(common.state_dir() / "missions" / r["task_id"] / "checkpoint.json", {})
    steps = [{"name": k, "status": v.get("status")} for k, v in sorted(cp.get("steps", {}).items())]
    expected = 10 if r.get("action") == "minimum_loop" else 2
    pr = progress(steps + [{"status": "PENDING"}] * max(0, expected - len(steps)))
    dur = None
    if r.get("started_at") and r.get("completed_at"):
        try:
            a = datetime.datetime.fromisoformat(r["started_at"].replace("Z", "+00:00"))
            b = datetime.datetime.fromisoformat(r["completed_at"].replace("Z", "+00:00"))
            dur = fmt_duration((b - a).total_seconds())
        except ValueError:
            dur = None
    return {"task_id": r["task_id"], "title": r["manifest"]["title"], "state": r["state"], "action": r.get("action"),
            "proposal_state": r.get("proposal_state"), "result": r.get("minimum_result"), "progress": pr, "duration": dur,
            "created_at": r.get("created_at"), "approval": r["manifest"].get("approval_required"),
            "attempts": cp.get("state", {}).get("attempt"), "review_rounds": cp.get("state", {}).get("review_round"),
            "resumes": cp.get("resumes", 0)}


_SECRET_RULES = [
    (_re.compile(r"(?i)\b(password|passwd|pwd|token|secret|api_key|apikey)(\s*[:=]\s*)\S+"), lambda m: m.group(1) + m.group(2) + "[REDACTED]"),
    (_re.compile(r"(?i)\b(bearer )\S+"), lambda m: m.group(1) + "[REDACTED]"),
    (_re.compile(r"tskey-[A-Za-z0-9-]+"), lambda m: "[REDACTED]"),
    (_re.compile(r"\b[0-9a-fA-F]{32,}\b"), lambda m: "[REDACTED]"),
]


def redact(text):
    """Own reviewed helper (not the candidate MA-009 code): secrets never reach the phone."""
    if not isinstance(text, str):
        return text
    for rx, fn in _SECRET_RULES:
        text = rx.sub(fn, text)
    return text


_STATI = {"INTEGRATED": "integrata", "VERIFIED_TRAINING": "verificata (addestramento)", "QUARANTINE": "in quarantena",
          "ADMISSION_REFUSED": "rifiutata", "PLAN_PROPOSAL_ONLY": "proposta pronta"}


def view_notifications(since=""):
    """Result notifications derived read-only from the queue (no new store): one per finished mission, newest first."""
    out = []
    for r in loop.queue().list_all():
        res = r.get("minimum_result") or {}
        when = r.get("completed_at") or r.get("updated_at") or ""
        if r["state"] not in ("COMPLETED", "BLOCKED", "FAILED") or not res or (since and when <= since):
            continue
        mid = (r.get("action_params") or {}).get("mission_id") or r["task_id"]
        cp = common.read_json(common.state_dir() / "missions" / r["task_id"] / "checkpoint.json", {})
        parts = []
        if isinstance(res.get("commit"), str) and res["commit"]:
            parts.append("commit " + res["commit"][:8])
        if isinstance(res.get("reason"), str) and res["reason"]:
            parts.append("motivo: " + res["reason"])
        a = cp.get("state", {}).get("attempt")
        if isinstance(a, int) and not isinstance(a, bool) and a >= 0:
            parts.append("%d tentativi" % a)
        body = " · ".join(parts) or "nessun dettaglio"
        body = body if len(body) <= 180 else body[:179] + "…"
        out.append({"task_id": r["task_id"], "at": when, "title": redact("%s %s" % (mid, _STATI.get(res.get("outcome"), "terminata"))),
                    "body": redact(body), "outcome": res.get("outcome")})
    out.sort(key=lambda x: x["at"], reverse=True)
    return {"notifications": out[:30], "server_time": common.now_iso()}


def view_missions():
    rows = [_mission_row(r) for r in loop.queue().list_all()]
    rows.sort(key=lambda x: x["created_at"] or "", reverse=True)
    return {"missions": rows}


def view_mission(task_id):
    r = loop.queue().get(task_id)
    row = _mission_row(r)
    mid = (r.get("action_params") or {}).get("mission_id")
    row["messages"] = [{"seq": m["seq"], "from": m["from"], "to": m["to"], "kind": m["kind"], "at": m["at"],
                        "content": redact(m["content"][:1500]) if isinstance(m["content"], str) else m["content"]} for m in messages.for_mission(mid)][-12:]
    row["evidence"] = common.read_json(common.state_dir() / "evidence" / ("%s.json" % mid), None) is not None
    return row


def view_registry(q=""):
    files = knowledge.register_files(q, limit=30)
    out = []
    for f in files[:30]:
        text = knowledge.register_read(f["name"]) or ""
        d = parse_delta(text)
        out.append(dict(f, **{k: d.get(k) for k in ("title", "date", "certified", "summary")}))
    return {"deltas": out, "knowledge": knowledge.search(q, 15)}


# ------------------------------------------------------------------ chat
JARVIS_RULES = ("Sei Jarvis, l'assistente personale di Max per il progetto NEXUS. Rispondi in italiano, in modo breve e concreto. "
                "Il motore che scrive le frasi e' il modello locale %s sul PC di Max. Usa SOLO i dati reali forniti nel contesto: "
                "se un dato non c'e', dillo. Non dichiarare mai di aver eseguito azioni: puoi solo descrivere stato e proposte. "
                "Le funzioni non disponibili sono: voce, notifiche push, accesso fuori casa, trading, deploy, spesa.")


def chat(text, history):
    text = clean_text(text)
    if not text:
        return {"ok": False, "error": "EMPTY"}
    st = view_status()
    ms = view_missions()["missions"][:6]
    ctx = {"pc": {k: st["pc"].get(k) for k in ("cpu_pct", "ram_free_h", "ram_total_h", "disk_free_h", "uptime_h")},
           "ollama": st["services"]["ollama"], "ciclo": st["services"]["loop"], "confinamento": st["services"]["confinement"],
           "missioni": [{"id": m["task_id"], "titolo": m["title"], "stato": m["state"], "esito": (m["result"] or {}).get("outcome")} for m in ms]}
    hist = ""
    for h in (history or [])[-6:]:
        if isinstance(h, dict) and isinstance(h.get("text"), str):
            hist += ("Max: " if h.get("role") == "user" else "Jarvis: ") + clean_text(h["text"])[:500] + "\n"
    prompt = (JARVIS_RULES % CHAT_MODEL) + "\n\nCONTESTO REALE (JSON, letto ora dal PC):\n" + json.dumps(ctx, ensure_ascii=False) + \
        "\n\n" + hist + "Max: " + text + "\nJarvis:"
    with _chat_lock:
        t0 = time.time()
        res = ow.call_local_model(prompt, model=CHAT_MODEL, num_ctx=4096, timeout=180, temperature=0.3, num_predict=350, keep_alive="1m")
    common.append_jsonl(common.state_dir() / "inference_usage.jsonl", {"at": common.now_iso(), "agent": "jarvis-chat", "model": CHAT_MODEL,
                        "success": res.get("success"), "error": res.get("error"), "wall_s": round(time.time() - t0, 2),
                        "eval_count": res.get("eval_count"), "endpoint": ow.OLLAMA_BASE, "premium": False})
    if not res.get("success"):
        return {"ok": False, "error": res.get("error"), "explain": "Il modello locale non ha risposto (risorse o servizio). Nessuna azione eseguita."}
    return {"ok": True, "reply": redact((res.get("response_text") or "").strip()[:4000]), "model": CHAT_MODEL, "seconds": res.get("wall_seconds"),
            "local": True}


# ------------------------------------------------------------------ loop control
def loop_running():
    p = _loop_proc["p"]
    if p is not None and p.poll() is None:
        return True
    return bool(common.read_json(common.state_dir() / "loop_status.json", {}).get("running"))


def view_delegations():
    out = []
    for p in sorted((common.state_dir() / "delegations").glob("DLG-*.json")) if (common.state_dir() / "delegations").exists() else []:
        try:
            rec = delegation.load(p.stem, verify_active=False)
        except delegation.DelegationError as e:
            out.append({"delegation_id": p.stem, "error": e.reason})
            continue
        v = delegation.view(rec)
        q = loop.queue()
        v["missions"] = [{"task_id": r["task_id"], "state": r["state"], "title": r["manifest"]["title"],
                          "result": (r.get("minimum_result") or {}).get("outcome")}
                         for r in q.list_all() if (r.get("action_params") or {}).get("delegation_id") == rec["delegation_id"]]
        v["activity_chain_ok"] = delegation.verify_activity(rec["delegation_id"])
        out.append(v)
    return {"delegations": out, "presets": {"departments": sorted(delegation.DEPARTMENTS), "tools": sorted(delegation.TOOLS)}}


def view_delegation_activity(did, limit=80):
    rows = common.read_jsonl(common.state_dir() / "delegations" / (did + ".activity.jsonl"))
    return {"delegation_id": did, "chain_ok": delegation.verify_activity(did), "activity": rows[-limit:]}


DEFAULT_DELEGATION = {"tools": ["local_models", "appcontainer_tests", "hidden_oracle", "git_candidate_commit", "deterministic_worker",
                                "knowledge", "mission_factory", "team_exchange"],
                      "repositories": ["NEXUS_FCC01 (integration/delegated-autonomy-01)"],
                      "file_globs": ["server/jarvis_v1/minimum/generated/*.py", "server/jarvis_v1/minimum/generated/tests/*.py"],
                      "mission_patterns": ["MA-*", "DT-*"],
                      "resources": {"max_ram_gb": 6, "max_missions": 5, "max_inferences_per_mission": 20}}


def delegation_spec(body):
    """Owner's form -> spec. Only whitelisted keys; anything else is ignored (never widened server-side)."""
    spec = json.loads(json.dumps(DEFAULT_DELEGATION))
    objs = body.get("objectives")
    if isinstance(objs, str):
        objs = [clean_text(x) for x in objs.splitlines() if clean_text(x)]
    spec["objectives"] = objs if isinstance(objs, list) else []
    spec["departments"] = body.get("departments") if isinstance(body.get("departments"), list) else ["engineering"]
    for k in ("tools", "file_globs", "mission_patterns", "repositories"):
        if isinstance(body.get(k), list):
            spec[k] = body[k]
    if isinstance(body.get("resources"), dict):
        spec["resources"].update({k: v for k, v in body["resources"].items() if k in spec["resources"]})
    h = body.get("hours", 8)
    spec["duration_s"] = int(h * 3600) if isinstance(h, (int, float)) and 0 < h <= 168 else 0
    spec["premium_budget_eur"] = body.get("premium_budget_eur", 0)
    return spec


def start_loop(n, delegation_id=None):
    if loop_running():
        return {"ok": False, "error": "LOOP_ALREADY_RUNNING"}
    if common.stop_requested():
        return {"ok": False, "error": "STOP_FLAG_PRESENT"}
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    log = open(common.state_dir() / "loop_stdout.log", "a", encoding="utf-8")
    flags = 0x08000000 if os.name == "nt" else 0          # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "jarvis_v1.minimum.loop", "run", "--max", str(n)] + (["--delegation", delegation_id] if delegation_id else [])
    _loop_proc["p"] = subprocess.Popen(cmd,
                                       cwd=str(common.SERVER_DIR), stdout=log, stderr=subprocess.STDOUT, env=env, creationflags=flags)
    return {"ok": True, "pid": _loop_proc["p"].pid, "max": n}


# ------------------------------------------------------------------ HTTP
class TLSServer(ThreadingHTTPServer):
    """TLS handshake happens in the per-connection worker thread, so a slow or idle client never blocks accept()."""
    daemon_threads = True

    def __init__(self, addr, handler, ctx):
        self.ctx = ctx
        super().__init__(addr, handler)

    def finish_request(self, request, client_address):
        request.settimeout(30)
        try:
            tls = self.ctx.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError):
            return
        try:
            self.RequestHandlerClass(tls, client_address, self)
        finally:
            try:
                tls.close()
            except OSError:
                pass


class Handler(BaseHTTPRequestHandler):
    server_version = "JarvisMobile"
    sys_version = ""
    timeout = 30

    def log_message(self, fmt, *args):
        common.append_jsonl(common.state_dir() / "mobile_access.jsonl", {"at": common.now_iso(), "addr": self._client()[0], "via_tailnet": self._client()[1],
                            "line": (fmt % args)[:200]})

    def _headers(self, code, ctype, length, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.send_header("Strict-Transport-Security", "max-age=86400")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def _json(self, code, obj, extra=None):
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self._headers(code, "application/json; charset=utf-8", len(body), extra)
        self.wfile.write(body)

    def _token(self):
        c = SimpleCookie()
        try:
            c.load(self.headers.get("Cookie") or "")
        except Exception:  # noqa: BLE001
            return None
        return c[COOKIE].value if COOKIE in c else None

    def _session(self):
        return auth.session_for(self._token())

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("BODY_TOO_LARGE")
        raw = self.rfile.read(n) if n else b"{}"
        data = json.loads(raw.decode("utf-8") or "{}")
        if not isinstance(data, dict):
            raise ValueError("BODY_NOT_OBJECT")
        return data

    def _same_origin(self):
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        if urlparse(origin).netloc == (self.headers.get("Host") or ""):
            return True
        # behind `tailscale serve` (tailnet only) the Host may be rewritten: accept only the owner-authorized tailnet origin
        return self._client()[1] and origin in (private_access().get("allowed_origins") or [])

    def _client(self):
        """(effective client ip, via_tailnet_proxy, tailscale login). The server binds loopback only; a request carrying the
        headers of `tailscale serve` comes from the tailnet through the local Tailscale daemon."""
        peer = self.client_address[0]
        xff = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        login = self.headers.get("Tailscale-User-Login") or ""
        if peer in ("127.0.0.1", "::1") and (xff or login):
            return xff or "?", True, login
        return peer, False, ""

    def _private_ok(self):
        """PRIVATE ACCESS 01: tailnet requests only from the owner-authorized devices (exact tailnet IPs) and logins.
        Fail-closed: without the owner's authorization file every proxied request is refused."""
        ip, via, login = self._client()
        if not via:
            return True
        pa = private_access()
        if not str(pa.get("authorized_by", "")).startswith("owner"):
            return False
        if ip not in (pa.get("allowed_tailnet_ips") or []):
            return False
        allowed = pa.get("allowed_logins") or []
        return not allowed or login in allowed

    def do_GET(self):  # noqa: N802
        u = urlparse(self.path)
        if not self._private_ok():
            return self._json(403, {"error": "DEVICE_NOT_AUTHORIZED"})
        if u.path in STATIC:
            name, ctype = STATIC[u.path]
            data = (PWA_DIR / name).read_bytes()
            self._headers(200, ctype, len(data))
            self.wfile.write(data)
            return
        if not u.path.startswith("/api/"):
            return self._json(404, {"error": "NOT_FOUND"})
        if u.path == "/api/session":
            s = self._session()
            return self._json(200, {"authenticated": bool(s), "password_configured": auth.password_configured(), "version": VERSION})
        if not self._session():
            return self._json(401, {"error": "AUTH_REQUIRED"})
        q = parse_qs(u.query)
        try:
            if u.path == "/api/status":
                return self._json(200, view_status())
            if u.path == "/api/agents":
                return self._json(200, view_agents())
            if u.path == "/api/missions":
                return self._json(200, view_missions())
            m = re.fullmatch(r"/api/missions/(TASK_[A-Za-z0-9_]{1,60})", u.path)
            if m:
                return self._json(200, view_mission(m.group(1)))
            if u.path == "/api/registry":
                return self._json(200, view_registry((q.get("q") or [""])[0][:60]))
            m = re.fullmatch(r"/api/registry/(MASTER_REGISTER_DELTA_[A-Za-z0-9_\-]{1,120}\.md)", u.path)
            if m:
                text = knowledge.register_read(m.group(1))
                return self._json(200 if text is not None else 404, {"name": m.group(1), "text": text})
            if u.path == "/api/notifications":
                return self._json(200, view_notifications((q.get("since") or [""])[0][:40]))
            if u.path == "/api/capabilities":
                return self._json(200, {"capabilities": [{"id": a, "available": b, "detail": c} for a, b, c in CAPABILITIES]})
            if u.path == "/api/sessions":
                return self._json(200, {"sessions": auth.list_sessions()})
            if u.path == "/api/delegations":
                return self._json(200, view_delegations())
            m = re.fullmatch(r"/api/delegations/(DLG-[0-9a-f]{12})/activity", u.path)
            if m:
                return self._json(200, view_delegation_activity(m.group(1)))
        except KeyError:
            return self._json(404, {"error": "NOT_FOUND"})
        return self._json(404, {"error": "NOT_FOUND"})

    def do_POST(self):  # noqa: N802
        u = urlparse(self.path)
        addr = self._client()[0]
        try:
            body = self._body()                       # always drain the (bounded) body first: a refused request still ends cleanly
        except (ValueError, UnicodeDecodeError):
            return self._json(400, {"error": "BAD_BODY"})
        if not self._private_ok():
            return self._json(403, {"error": "DEVICE_NOT_AUTHORIZED"})
        if self.headers.get("X-Jarvis-Request") != "1" or not self._same_origin():
            return self._json(403, {"error": "CSRF_REFUSED"})
        if u.path == "/api/login":
            if auth.rate_limited(addr):
                return self._json(429, {"error": "TOO_MANY_ATTEMPTS", "retry_after_s": auth.WINDOW_S})
            if not auth.password_configured():
                return self._json(503, {"error": "PASSWORD_NOT_CONFIGURED"})
            if not auth.check_password(body.get("password")):
                auth.record_fail(addr)
                time.sleep(0.5)
                return self._json(401, {"error": "WRONG_PASSWORD"})
            token = auth.new_session(addr, self.headers.get("User-Agent"))
            cookie = "%s=%s; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=%d" % (COOKIE, token, auth.SESSION_TTL_S)
            return self._json(200, {"ok": True}, {"Set-Cookie": cookie})
        s = self._session()
        if not s:
            return self._json(401, {"error": "AUTH_REQUIRED"})
        if u.path == "/api/logout":
            auth.revoke(self._token())
            return self._json(200, {"ok": True}, {"Set-Cookie": "%s=; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=0" % COOKIE})
        if u.path == "/api/sessions/revoke_all":
            auth.revoke_all()
            return self._json(200, {"ok": True})
        # privilege separation: STOP, logout and revoke are always allowed; anything that makes work RUN (approve, resume,
        # start) needs a recent login (step-up), so a stolen long-lived cookie cannot start execution.
        if (u.path in ("/api/resume", "/api/loop/start", "/api/delegations") or re.fullmatch(r"/api/missions/[^/]+/approve", u.path)
                or re.fullmatch(r"/api/delegations/[^/]+/(modify|start)", u.path)) and \
                time.time() - s.get("created", 0) > STEP_UP_S:
            return self._json(403, {"error": "REAUTH_REQUIRED", "note": "Per avviare o approvare serve un accesso recente: esci e rientra."})
        if u.path == "/api/chat":
            try:
                return self._json(200, chat(body.get("text", ""), body.get("history")))
            except TypeError:
                return self._json(400, {"error": "BAD_TEXT"})
        if u.path == "/api/goals":
            text = clean_text(body.get("text", "") if isinstance(body.get("text"), str) else "")
            if len(text) < 5:
                return self._json(400, {"error": "GOAL_TOO_SHORT"})
            tid = loop.submit_goal(text)
            return self._json(200, {"ok": True, "task_id": tid, "state": "WAITING_APPROVAL", "note": "Proposta registrata. Nulla viene eseguito prima dell'approvazione."})
        m = re.fullmatch(r"/api/missions/(TASK_[A-Za-z0-9_]{1,60})/(approve|reject)", u.path)
        if m:
            try:
                rec = loop.decide(m.group(1), m.group(2) == "approve", who="owner@jarvis-mobile:%s" % s["id"])
                return self._json(200, {"ok": True, "state": rec["state"]})
            except (KeyError, ValueError) as e:
                return self._json(409, {"error": str(e)})
        # DA01: the owner authorizes, inspects, modifies (= new signed revision) and revokes the operational delegation
        if u.path == "/api/delegations":
            try:
                rec = delegation.issue(self._token(), delegation_spec(body))
                return self._json(200, {"ok": True, "delegation": delegation.view(rec)})
            except delegation.DelegationError as e:
                return self._json(400, {"error": e.reason})
        m = re.fullmatch(r"/api/delegations/(DLG-[0-9a-f]{12})/(modify|revoke|start)", u.path)
        if m:
            did, act = m.group(1), m.group(2)
            try:
                if act == "revoke":
                    return self._json(200, delegation.revoke(self._token(), did, "revocata dal proprietario (Jarvis Mobile)"))
                if act == "modify":
                    allowed = {k: v for k, v in delegation_spec(body).items() if k in body or (k == "duration_s" and "hours" in body)}
                    rec = delegation.modify(self._token(), did, allowed)
                    return self._json(200, {"ok": True, "delegation": delegation.view(rec)})
                rec = delegation.load(did)
                n = body.get("max", rec["resources"]["max_missions"])
                n = n if isinstance(n, int) and 1 <= n <= rec["resources"]["max_missions"] else 1
                return self._json(200, start_loop(n, did))
            except delegation.DelegationError as e:
                return self._json(409, {"error": e.reason})
        if u.path == "/api/stop":
            (common.state_dir() / "STOP").write_text(common.now_iso(), encoding="utf-8")
            return self._json(200, {"ok": True, "note": "STOP registrato: il ciclo si ferma alla fine del passo in corso."})
        if u.path == "/api/resume":
            (common.state_dir() / "STOP").unlink(missing_ok=True)
            return self._json(200, {"ok": True})
        if u.path == "/api/loop/start":
            n = body.get("max", 1)
            n = n if isinstance(n, int) and 1 <= n <= 10 else 1
            return self._json(200, start_loop(n))
        return self._json(404, {"error": "NOT_FOUND"})


# ------------------------------------------------------------------ TLS
def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))           # no packet is sent for UDP connect; picks the LAN interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def ensure_cert(ips):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    d = common.state_dir() / "tls"
    d.mkdir(exist_ok=True)
    cert_p, key_p, meta_p = d / "cert.pem", d / "key.pem", d / "meta.json"
    meta = common.read_json(meta_p, {})
    if cert_p.exists() and key_p.exists() and set(meta.get("ips", [])) >= set(ips):
        return cert_p, key_p, meta
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Jarvis NEXUS (%s)" % socket.gethostname())])
    now = datetime.datetime.now(datetime.timezone.utc)
    san = [x509.DNSName("localhost"), x509.DNSName(socket.gethostname())] + [x509.IPAddress(ipaddress.ip_address(i)) for i in sorted(set(ips))]
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=397)).add_extension(x509.SubjectAlternativeName(san), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(key, hashes.SHA256()))
    key_p.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    cert_p.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    fp = cert.fingerprint(hashes.SHA256()).hex(":").upper()
    meta = {"ips": sorted(set(ips)), "sha256_fingerprint": fp, "created": common.now_iso(), "not_after": cert.not_valid_after_utc.isoformat()}
    common.atomic_write_json(meta_p, meta)
    return cert_p, key_p, meta


def private_access():
    return common.read_json(common.state_dir() / PRIVATE_ACCESS_FILE, {}) or {}


def exposure_allowed(host):
    """Loopback always; any other bind only with the owner's written authorization for that exact host (MA03 §5)."""
    try:
        if ipaddress.ip_address(host).is_loopback:
            return True, "loopback"
    except ValueError:
        return False, "host non valido"
    auth_rec = common.read_json(common.state_dir() / EXPOSURE_FILE, {})
    if auth_rec.get("authorized_by", "").startswith("owner") and auth_rec.get("host") == host:
        return True, "autorizzazione del proprietario del %s" % auth_rec.get("at")
    return False, "esposizione oltre il loopback non autorizzata dal proprietario"


def serve(host, port):
    ok, why = exposure_allowed(host)
    if not ok:
        raise SystemExit("REFUSED_BIND %s: %s" % (host, why))
    ips = ["127.0.0.1"] + ([host] if host not in ("0.0.0.0", "127.0.0.1") else [lan_ip()] if host == "0.0.0.0" else [])
    cert_p, key_p, meta = ensure_cert(ips)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(str(cert_p), str(key_p))
    httpd = TLSServer((host, port), Handler, ctx)
    agents.register_identities()
    info = {"pid": os.getpid(), "host": host, "port": port, "urls": ["https://%s:%d/" % (i, port) for i in ips if i != "127.0.0.1"] or ["https://127.0.0.1:%d/" % port],
            "cert_sha256": meta["sha256_fingerprint"], "started": common.now_iso(), "version": VERSION,
            "password_configured": auth.password_configured()}
    common.atomic_write_json(common.state_dir() / "mobile_server.json", info)
    print(json.dumps(info, ensure_ascii=False), flush=True)
    httpd.serve_forever()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="jarvis_v1.minimum.mobile_server")
    ap.add_argument("--host", default="127.0.0.1", help="127.0.0.1 (solo PC) oppure 0.0.0.0 (rete di casa)")
    ap.add_argument("--port", type=int, default=8790)
    a = ap.parse_args(argv)
    serve(a.host, a.port)


if __name__ == "__main__":
    main()
