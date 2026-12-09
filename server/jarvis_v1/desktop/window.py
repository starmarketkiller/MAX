"""Jarvis window. Tkinter is already part of the installed Python."""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from .gateway_auth import activate_desktop_gateway, explicit_path
from .profile_store import CATEGORIES
from .session import SLOW_NOTICE, DesktopSession
from .stream_client import read_configured_stream
from .stream_turn import visible_prefix
from .worktrees import format_worktrees

LABELS = {
    "preferences": "Preferenze",
    "goals": "Obiettivi",
    "tools": "Strumenti",
    "projects": "Progetti",
}


def wait_progress(elapsed_s: int) -> str:
    """Visible wait clock. It does not stream tokens and does not claim the model is ready."""
    elapsed = max(0, int(elapsed_s))
    return f"{SLOW_NOTICE} Tempo di attesa: {elapsed} s."


def default_home() -> Path:
    root = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(root) / "NEXUS" / "jarvis-desktop"


def default_repo() -> Path:
    return Path(__file__).resolve().parents[3]


class JarvisWindow:
    def __init__(self, session: DesktopSession):
        self.session = session
        self.root = tk.Tk()
        self.root.title("Jarvis")
        self.root.geometry("760x640")
        self._busy = False
        self._wait_started = 0.0
        self._worker = None
        self.status = tk.StringVar(value="Controllo il collegamento…")
        self.progress = tk.StringVar(value="")
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh_connection()
        self._show_history()

    def _build(self) -> None:
        bar = ttk.Frame(self.root, padding=8)
        bar.pack(fill="x")
        ttk.Label(bar, textvariable=self.status).pack(side="left")
        ttk.Button(bar, text="Stop di emergenza", command=self._stop).pack(side="right")
        book = ttk.Notebook(self.root)
        book.pack(fill="both", expand=True, padx=8, pady=4)
        self.chat = ttk.Frame(book, padding=8)
        self.state = ttk.Frame(book, padding=8)
        self.profile_tab = ttk.Frame(book, padding=8)
        self.notes = ttk.Frame(book, padding=8)
        self.knowledge = ttk.Frame(book, padding=8)
        book.add(self.chat, text="Conversazione")
        book.add(self.state, text="Stato")
        book.add(self.knowledge, text="Conoscenza NEXUS")
        book.add(self.profile_tab, text="Profilo")
        book.add(self.notes, text="Notifiche")
        self.transcript = tk.Text(self.chat, wrap="word", height=22, state="disabled")
        self.transcript.pack(fill="both", expand=True)
        self.entry = tk.Text(self.chat, wrap="word", height=4)
        self.entry.pack(fill="x", pady=6)
        actions = ttk.Frame(self.chat)
        actions.pack(fill="x")
        self.send_button = ttk.Button(actions, text="Invia", command=self.send)
        self.send_button.pack(side="left")
        self.cancel_button = ttk.Button(actions, text="Interrompi l'attesa", command=self.cancel,
                                        state="disabled")
        self.cancel_button.pack(side="left", padx=6)
        ttk.Label(self.chat, textvariable=self.progress, wraplength=700).pack(anchor="w", pady=4)
        self.state_text = tk.Text(self.state, wrap="word", state="disabled")
        self.state_text.pack(fill="both", expand=True)
        ttk.Button(self.state, text="Aggiorna stato", command=self.show_status).pack(anchor="w", pady=6)
        self.fields = {}
        profile = self.session.profile.load()
        for name in CATEGORIES:
            ttk.Label(self.profile_tab, text=LABELS[name]).pack(anchor="w")
            box = tk.Text(self.profile_tab, height=3, wrap="word")
            value = (profile["categories"][name].get("value") or "")
            unknown = profile["categories"][name].get("verification") == "UNKNOWN"
            if unknown:
                box.insert("1.0", "")
            else:
                box.insert("1.0", value)
            box.pack(fill="x", pady=2)
            self.fields[name] = box
            ttk.Button(self.profile_tab, text=f"Salva {LABELS[name].lower()}",
                       command=lambda category=name: self.save_category(category)).pack(anchor="w")
        ttk.Label(self.profile_tab,
                  text="I campi vuoti restano UNKNOWN. La chat non li compila.").pack(anchor="w", pady=6)
        self.note_text = tk.Text(self.notes, wrap="word", state="disabled")
        self.note_text.pack(fill="both", expand=True)
        ttk.Label(self.notes, text="Le notifiche iPhone sono spente. Nessun collegamento remoto.").pack(anchor="w")
        self._render_notes()
        self._build_knowledge()

    def _build_knowledge(self) -> None:
        from jarvis_v1.desk_knowledge.model import QUICK
        quick = ttk.Frame(self.knowledge)
        quick.pack(fill="x")
        for key, label in QUICK:
            ttk.Button(quick, text=label, command=lambda name=key: self.ask_knowledge_quick(name)).pack(side="left", padx=2)
        self.knowledge_entry = tk.Text(self.knowledge, height=3, wrap="word")
        self.knowledge_entry.pack(fill="x", pady=6)
        actions = ttk.Frame(self.knowledge)
        actions.pack(fill="x")
        ttk.Button(actions, text="Chiedi alle fonti", command=self.ask_knowledge).pack(side="left")
        ttk.Button(actions, text="Riepilogo operativo", command=self.show_brief).pack(side="left", padx=6)
        self.knowledge_text = tk.Text(self.knowledge, wrap="word", state="disabled")
        self.knowledge_text.pack(fill="both", expand=True, pady=6)
        self._knowledge_candidate = None

    def _candidate(self):
        if self._knowledge_candidate is not None:
            return self._knowledge_candidate
        from jarvis_v1.desk_knowledge.model import KnowledgeCandidate
        from jarvis_v1.knowledge_pilot import build_index
        try:
            index = build_index()
        except Exception:
            index = None
        self._knowledge_candidate = KnowledgeCandidate(index)
        return self._knowledge_candidate

    def _show_knowledge(self, text: str) -> None:
        self.knowledge_text.configure(state="normal")
        self.knowledge_text.delete("1.0", "end")
        self.knowledge_text.insert("1.0", text)
        self.knowledge_text.configure(state="disabled")

    def ask_knowledge(self) -> None:
        from jarvis_v1.desk_knowledge.window import _format
        view = self._candidate().ask(self.knowledge_entry.get("1.0", "end"))
        self._show_knowledge(_format(view))

    def ask_knowledge_quick(self, key: str) -> None:
        from jarvis_v1.desk_knowledge.window import _format
        self._show_knowledge(_format(self._candidate().quick(key)))

    def show_brief(self) -> None:
        from jarvis_v1.desk_knowledge.chief import brief
        report = brief(self._candidate().index or {})
        lines = [
            f"Stato: {report['state']}. Non è lo stato live.",
            f"Ultimo aggiornamento delle fonti: {report['updated_at']}",
            "Decisioni pendenti:",
        ]
        for item in report["pending_decisions"]:
            lines.append(f"- {item['id']}: {item['summary']}")
        if not report["pending_decisions"]:
            lines.append("- Nessuna nell'indice.")
        lines.extend(["", "Prossimo passo:", report["next_step"]])
        self._show_knowledge("\n".join(lines))

    def refresh_connection(self) -> None:
        info = self.session.connection()
        self.status.set(info["label"])

    def send(self) -> None:
        text = self.entry.get("1.0", "end").strip()
        if self._busy:
            return
        self.entry.delete("1.0", "end")
        if self.session.is_markdown_save_request(text):
            self.session.save_last_reply_markdown()
            self._finish({"ok": True, "message": ""})
            return
        self._busy = True
        self._wait_started = time.monotonic()
        self.send_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.progress.set(wait_progress(0))
        self._live = ""
        self._tick_wait()

        def work() -> None:
            reader = self.session.stream_reader or self._stream_reader()
            deadline = getattr(self.session, "reply_deadline_s", None)
            result = self.session.send_stream(text, reader, deadline_s=deadline)
            if result.get("state") == "COMPLETED":
                result = {**result, "ok": True, "reply": result.get("text"), "message": result.get("text")}
            else:
                result = {**result, "ok": False, "message": result.get("text") or "Attesa interrotta."}
            self._pending_result = result
            self._post(self._apply_pending)

        self._pending_result = None
        self._worker = threading.Thread(target=work, daemon=True)
        self._worker.start()

    def _apply_pending(self) -> None:
        result = getattr(self, "_pending_result", None)
        if result is None or not self._busy:
            return
        self._pending_result = None
        self._finish(result)

    def _tick_wait(self) -> None:
        if getattr(self, "_pending_result", None) is not None:
            self._apply_pending()
            return
        if not self._busy:
            return
        if not getattr(self, "_live", ""):
            elapsed = int(time.monotonic() - self._wait_started)
            self.progress.set(wait_progress(elapsed))
        self.root.after(200, self._tick_wait)

    def _finish(self, result: dict) -> None:
        self._busy = False
        self.send_button.configure(state="normal")
        self.cancel_button.configure(state="disabled")
        self.progress.set("")
        self.transcript.configure(state="normal")
        self.transcript.delete("1.0", "end")
        self.transcript.configure(state="disabled")
        self._show_history()
        last = self.session.history[-1]["text"] if self.session.history else ""
        if not result.get("ok") and result.get("message") and result.get("message") != last:
            self._append("Jarvis", result["message"])
        self.refresh_connection()

    def _stream_reader(self):
        def reader(message, history, is_cancelled):
            def on_token(piece: str) -> None:
                self._live = getattr(self, "_live", "") + piece
                self._post(lambda p=self._live: self.progress.set(p[-240:]))

            return read_configured_stream(message, history, is_cancelled, on_token=on_token)

        return reader

    def _post(self, callback) -> None:
        try:
            self.root.after(0, callback)
        except RuntimeError:
            return

    def _live_token(self, piece: str) -> None:
        self._live = getattr(self, "_live", "") + piece
        self.progress.set(self._live[-240:])

    def cancel(self) -> None:
        self.session.cancel_wait()
        closer = getattr(self.session, "close_active_request", None)
        if closer is not None:
            closer()
        self.progress.set(
            "Interruzione registrata. Se la richiesta è in streaming, chiudo il flusso. "
            "Una risposta già completa in arrivo viene scartata.")

    def _stop(self) -> None:
        message = self.session.engage_stop()
        self.progress.set(message)
        self._render_notes()

    def show_status(self) -> None:
        text = self.session.status_text() + "\n\n" + format_worktrees(self.session.repo_root)
        self.state_text.configure(state="normal")
        self.state_text.delete("1.0", "end")
        self.state_text.insert("1.0", text)
        self.state_text.configure(state="disabled")

    def save_category(self, category: str) -> None:
        value = self.fields[category].get("1.0", "end")
        self.session.perform("update_confirmed_preference", explicit=True,
                             payload={"category": category, "value": value})

    def _show_history(self) -> None:
        for item in self.session.history:
            who = "Tu" if item.get("role") == "user" else "Jarvis"
            text = visible_prefix(item) + (item.get("text") or "")
            self._append(who, text)

    def _render_notes(self) -> None:
        lines = []
        for item in self.session.notifications.entries():
            lines.append(f"{item.get('title')}: {item.get('body')}")
        if not lines:
            lines.append("Nessuna notifica locale.")
        lines.append("")
        lines.append("Windows non mostra queste notifiche in questa versione.")
        lines.append("iPhone: disabilitato.")
        self.note_text.configure(state="normal")
        self.note_text.delete("1.0", "end")
        self.note_text.insert("1.0", "\n".join(lines))
        self.note_text.configure(state="disabled")

    def _append(self, who: str, text: str) -> None:
        self.transcript.configure(state="normal")
        self.transcript.insert("end", f"{who}\n{text}\n\n")
        self.transcript.configure(state="disabled")
        self.transcript.see("end")

    def close(self) -> None:
        self.session._save_history()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main(argv: list[str] | None = None) -> None:
    session = DesktopSession(default_home(), default_repo())
    auth = activate_desktop_gateway(session.repo_root, explicit=explicit_path(argv))
    session.chat_auth = auth["status"]
    JarvisWindow(session).run()
