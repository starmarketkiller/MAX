"""Desktop session. The window calls this; tests can call it without a screen."""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from jarvis_v1.awareness.skills import probe_gateway
from jarvis_v1.local_chat_cli import append_diag, diag_record, explain
from jarvis_v1.ministral_chat import ask_mistral_direct

from .gateway_auth import AUTH_MESSAGE
from .notifications import NotificationLog
from .permissions import decide
from .profile_store import CATEGORIES, ProfileStore
from .status_view import read_status
from .reply_quality import qualify_cutoff
from .stream_turn import public_diag, settle_turn

SLOW_NOTICE = (
    "Sto preparando la risposta sul computer. "
    "La prima frase può richiedere circa un minuto."
)
class DesktopSession:
    def __init__(self, home: Path, repo_root: Path, ask=None):
        self.home = Path(home)
        self.repo_root = Path(repo_root)
        self.home.mkdir(parents=True, exist_ok=True)
        self.profile = ProfileStore(self.home / "profile.json")
        self.notifications = NotificationLog(self.home / "notifications.json")
        self.history_path = self.home / "history.json"
        self.ask = ask
        self.emergency_stop = False
        self.cancel_requested = False
        self._active_closer = None
        self._completed_ids = set()
        self.stream_reader = None
        self.chat_auth = "not_loaded"
        self.history = self._load_history()
        self.profile.load()

    def connection(self, probe=probe_gateway) -> dict:
        started = time.monotonic()
        health = probe(2.0)
        elapsed_ms = round((time.monotonic() - started) * 1000, 2)
        reachable = bool(health.get("reachable"))
        ollama = health.get("ollama_reachable")
        authenticated = self.chat_auth == "ready"
        auth_text = AUTH_MESSAGE.get(self.chat_auth, AUTH_MESSAGE["not_loaded"])
        if not reachable:
            label = "Gateway non raggiungibile. " + auth_text
        elif not authenticated:
            label = "Gateway raggiungibile, " + auth_text[0].lower() + auth_text[1:]
        elif ollama is False:
            label = "Chat autenticata, Ollama non raggiungibile"
        elif ollama is True:
            label = "Chat pronta"
        else:
            label = "Chat autenticata, Ollama sconosciuto"
        return {"label": label, "reachable": reachable, "ollama_reachable": ollama,
                "chat_authenticated": authenticated, "connect_ms": elapsed_ms}

    def send(self, text: str, *, timeout: float | None = None) -> dict:
        if self.emergency_stop:
            return self._store("assistant", "Lo stop di emergenza è attivo. Non invio nulla.",
                               {"ok": False, "error": "EMERGENCY_STOP"})
        cleaned = (text or "").strip()
        if not cleaned:
            return {"ok": False, "error": "EMPTY_TEXT",
                    "message": "Scrivi una frase prima di inviare.", "history": list(self.history)}
        self.cancel_requested = False
        prior = [dict(item) for item in self.history]
        self.history.append({"role": "user", "text": cleaned})
        ask = self.ask or ask_mistral_direct
        result = ask(cleaned, prior, timeout=timeout, channel="desktop")
        reply = result.get("reply") if result.get("ok") and isinstance(result.get("reply"), str) else ""
        record = diag_record(result, prompt_chars=len(cleaned), reply_chars=len(reply))
        append_diag(self.home / "diag.jsonl", record)
        if self.cancel_requested:
            self.history.append({"role": "assistant", "text": "Attesa interrotta in questa finestra."})
            self._save_history()
            return {"ok": False, "error": "CANCELLED", "message": "Attesa interrotta in questa finestra.",
                    "history": list(self.history), "slow_notice": SLOW_NOTICE}
        if result.get("ok"):
            reply = result.get("reply") or ""
            self.history.append({"role": "assistant", "text": reply})
            self._save_history()
            return {"ok": True, "reply": reply, "latency_ms": result.get("latency_ms"),
                    "first_token_ms": None, "history": list(self.history), "slow_notice": SLOW_NOTICE}
        message = explain(result)
        self.history.append({"role": "assistant", "text": message})
        self._save_history()
        return {"ok": False, "error": result.get("error"), "message": message,
                "latency_ms": result.get("latency_ms"), "history": list(self.history),
                "slow_notice": SLOW_NOTICE}

    def cancel_wait(self) -> None:
        self.cancel_requested = True

    def close_active_request(self) -> None:
        self.cancel_requested = True
        closer = self._active_closer
        if closer is not None:
            closer()

    def commit_turn(self, request_id: str, text: str, status: str, reason: str | None = None) -> dict:
        settled = settle_turn(self.history, request_id=request_id, text=text, status=status,
                              completed_ids=self._completed_ids, reason=reason)
        self.history = settled["history"]
        self._completed_ids = settled["completed_ids"]
        if settled["stored"] != "duplicate_ignored":
            self._save_history()
        return settled

    def send_stream(self, text: str, reader, deadline_s: float | None = None) -> dict:
        if self.emergency_stop:
            return self._store("assistant", "Lo stop di emergenza è attivo. Non invio nulla.",
                               {"ok": False, "error": "EMERGENCY_STOP", "state": "BLOCKED"})
        cleaned = (text or "").strip()
        if not cleaned:
            return {"ok": False, "error": "EMPTY_TEXT", "state": "EMPTY",
                    "message": "Scrivi una frase prima di inviare.", "history": list(self.history)}
        request_id = uuid.uuid4().hex
        self.cancel_requested = False
        cancelled = {"value": False}
        bridge = {"close": None}

        def is_cancelled() -> bool:
            return cancelled["value"]

        def register(close) -> None:
            bridge["close"] = close

        is_cancelled.register = register

        def closer() -> None:
            cancelled["value"] = True
            self.cancel_requested = True
            close = bridge.get("close")
            if close is not None:
                close()

        self._active_closer = closer
        prior = [dict(item) for item in self.history]
        self.history.append({"role": "user", "text": cleaned, "request_id": request_id})
        started = time.monotonic()
        if deadline_s is not None and deadline_s > 0:
            box: dict = {}

            def run_reader() -> None:
                try:
                    box["result"] = reader(cleaned, prior, is_cancelled)
                except Exception as exc:
                    box["error"] = exc
                finally:
                    if self._active_closer is closer:
                        self._active_closer = None

            worker = threading.Thread(target=run_reader, daemon=True)
            worker.start()
            worker.join(deadline_s)
            if worker.is_alive():
                threading.Thread(target=worker.join, daemon=True).start()
                result = {"ok": False, "text": "La risposta non è arrivata entro il tempo limite.",
                          "state": "TIMEOUT", "reason": "DEADLINE", "partial": True}
            elif "error" in box:
                result = {"ok": False, "text": "", "state": "ERROR",
                          "reason": type(box["error"]).__name__}
            else:
                result = box.get("result") or {"ok": False, "text": "", "state": "ERROR",
                                               "reason": "READER_FAILED"}
        else:
            try:
                result = reader(cleaned, prior, is_cancelled)
            finally:
                self._active_closer = None
        partial = result.get("text") if isinstance(result.get("text"), str) else ""
        if cancelled["value"]:
            status, reason = "CANCELLED", "USER_CANCEL"
        else:
            status = result.get("state") or "INTERRUPTED"
            reason = result.get("reason") or ("MODEL_DONE" if status == "COMPLETED" else "UNKNOWN")
        if status == "COMPLETED":
            partial = qualify_cutoff(partial)
            if not partial.strip():
                status, reason = "ERROR", "EMPTY_MODEL_RESPONSE"
        elif not partial.strip():
            partial = reason
        settled = self.commit_turn(request_id, partial, status, reason=reason)
        diag = public_diag({
            "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
            "request_id": request_id,
            "state": status,
            "reason": reason,
            "partial": status != "COMPLETED",
            "elapsed_ms": round((time.monotonic() - started) * 1000, 2),
            "token_events": result.get("token_events"),
            "error_class": result.get("error_class"),
            "reply_chars": len(partial),
            "text": partial,
        })
        self._append_diag("stream_diag.jsonl", diag)
        return {"ok": status == "COMPLETED", "error": None if status == "COMPLETED" else status,
                "state": settled["state"], "reason": reason, "stored": settled["stored"],
                "request_id": request_id, "text": partial, "history": list(self.history)}

    def engage_stop(self) -> str:
        self.emergency_stop = True
        self.notifications.add("Stop di emergenza", "Nuove richieste bloccate in questa finestra.")
        return ("Stop di emergenza attivo. Non parto con nuove richieste e non controllo "
                "i programmi esterni che non sono collegati a questa finestra.")

    def status_text(self, health_probe=None) -> str:
        return read_status(self.repo_root, health_probe=health_probe)

    def authorize(self, action: str, *, explicit: bool) -> dict:
        profile = self.profile.load()
        autonomy = profile.get("autonomy") or {}
        decision = decide(
            action, explicit=explicit, autonomy_level=autonomy.get("value"),
            verification=autonomy.get("verification") or "UNKNOWN",
            emergency_stop=self.emergency_stop)
        return {"allowed": decision.allowed, "reason": decision.reason}

    def perform(self, action: str, *, explicit: bool, payload: dict | None = None) -> dict:
        gate = self.authorize(action, explicit=explicit)
        if not gate["allowed"]:
            return {**gate, "ok": False}
        payload = payload or {}
        if action == "read_project_status":
            return {**gate, "ok": True, "text": self.status_text()}
        if action == "open_panel":
            name = payload.get("panel")
            if name not in {"chat", "status", "profile", "notifications"}:
                return {"ok": False, "allowed": False, "reason": "unknown_panel"}
            return {**gate, "ok": True, "panel": name}
        if action == "create_local_reminder":
            title = str(payload.get("title") or "").strip()
            when = str(payload.get("when") or "").strip()
            if not title or not when:
                return {"ok": False, "allowed": True, "reason": "missing_fields"}
            item = self.notifications.add(f"Promemoria: {title}", when)
            self._append_json("reminders.json", {"title": title, "when": when, "at": item["at"]})
            return {**gate, "ok": True, "windows_delivered": False}
        if action == "update_confirmed_preference":
            category = payload.get("category")
            if category not in CATEGORIES:
                return {"ok": False, "allowed": False, "reason": "unknown_category"}
            profile = self.profile.save_category(category, payload.get("value"))
            return {**gate, "ok": True, "verification": profile["categories"][category]["verification"]}
        if action == "organize_provided_notes":
            text = str(payload.get("text") or "").strip()
            if not text:
                return {"ok": False, "allowed": True, "reason": "missing_text"}
            folder = self.home / "notes"
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"{uuid.uuid4().hex}.txt"
            target.write_text(text, encoding="utf-8")
            return {**gate, "ok": True, "path_name": target.name}
        if action == "prepare_synthetic_task":
            title = str(payload.get("title") or "").strip()
            if not title:
                return {"ok": False, "allowed": True, "reason": "missing_title"}
            folder = self.home / "synthetic-tasks"
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"{uuid.uuid4().hex}.json"
            target.write_text(json.dumps({
                "title": title, "synthetic": True, "submitted": False,
                "dispatcher_started": False,
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            return {**gate, "ok": True, "submitted": False}
        if action == "process_user_supplied_document":
            return self._read_supplied(payload.get("path"))
        if action == "edit_local_reminder":
            return {**gate, "ok": True, "note": "modification stays in the local reminder file"}
        return {"ok": False, "allowed": False, "reason": "not_implemented"}

    def is_markdown_save_request(self, text: str) -> bool:
        cleaned = (text or "").strip().casefold().rstrip(".")
        return cleaned == "salva questa risposta in un file markdown"

    def save_last_reply_markdown(self) -> dict:
        """Write the last completed reply. The path is returned only after the write."""
        self.history.append({"role": "user", "text": "Salva questa risposta in un file Markdown"})
        previous = self._last_completed_reply()
        if previous is None:
            return self._store("assistant", "Non c'è una risposta da salvare.",
                               {"ok": False, "written": False, "path": None})
        folder = self.home / "saved-replies"
        target = folder / f"risposta-{uuid.uuid4().hex}.md"
        body = "# Risposta Jarvis\n\n" + previous + "\n"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if target.exists():
                raise FileExistsError(target)
            descriptor = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    handle.write(body)
            except Exception:
                if target.exists():
                    target.unlink()
                raise
        except OSError as exc:
            if isinstance(exc, FileExistsError):
                message = "Il file esiste già e non è stato modificato."
            else:
                detail = exc.strerror or exc.__class__.__name__
                message = f"Scrittura non riuscita: {detail}. Nessun file è stato salvato."
            return self._store("assistant", message, {"ok": False, "written": False, "path": None})
        return self._store("assistant", f"Risposta salvata in {target}",
                           {"ok": True, "written": True, "path": str(target)})

    def _last_completed_reply(self) -> str | None:
        for item in reversed(self.history):
            if item.get("role") != "assistant" or item.get("partial"):
                continue
            text = str(item.get("text") or "").strip()
            if text:
                return text
        return None

    def _read_supplied(self, raw) -> dict:
        if not isinstance(raw, str) or not raw:
            return {"ok": False, "allowed": True, "reason": "missing_path"}
        folder = (self.home / "inbox").resolve()
        folder.mkdir(parents=True, exist_ok=True)
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = folder / candidate
        try:
            resolved = candidate.resolve()
            resolved.relative_to(folder)
        except ValueError:
            return {"ok": False, "allowed": False, "reason": "path_outside_inbox"}
        if resolved.suffix.lower() not in {".txt", ".md"} or not resolved.is_file():
            return {"ok": False, "allowed": False, "reason": "unsupported_document"}
        text = resolved.read_text(encoding="utf-8")[:4000]
        return {"ok": True, "allowed": True, "reason": "explicit_local_grant", "chars": len(text)}

    def _store(self, role: str, text: str, result: dict) -> dict:
        self.history.append({"role": role, "text": text})
        self._save_history()
        return {**result, "message": text, "history": list(self.history)}

    def _load_history(self) -> list:
        if not self.history_path.is_file():
            return []
        data = json.loads(self.history_path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []

    def _save_history(self) -> None:
        self.history_path.write_text(json.dumps(self.history, ensure_ascii=False, indent=2),
                                     encoding="utf-8")

    def _append_diag(self, name: str, item: dict) -> None:
        path = self.home / name
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(public_diag(item), ensure_ascii=True) + "\n")

    def _append_json(self, name: str, item: dict) -> None:
        path = self.home / name
        current = []
        if path.is_file():
            current = json.loads(path.read_text(encoding="utf-8"))
        current.append(item)
        path.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
