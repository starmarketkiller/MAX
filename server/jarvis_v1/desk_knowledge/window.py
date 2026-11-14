"""Separate candidate window. It is not the running Jarvis client."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from jarvis_v1.knowledge_pilot import build_index

from .chief import brief
from .events import feed_from_index
from .model import QUICK, KnowledgeCandidate


def _format(view: dict) -> str:
    lines = [f"Stato evidenza: {view['state']}", ""]
    if view.get("historical"):
        lines.append("Fonte storica o dato non rimisurato. Non è lo stato di oggi.")
    if view.get("stale"):
        lines.append("Dato non aggiornato.")
    if view["state"] == "UNKNOWN":
        lines.append("UNKNOWN. Mancano prove nell'indice autorizzato.")
    lines.extend(["", view.get("answer") or "", "", "Citazioni:"])
    citations = view.get("citations") or []
    if not citations:
        lines.append("Nessuna.")
    for item in citations:
        if "document" in item:
            lines.append(
                f"- {item['source_id']} {item['document']} riga {item['line']} "
                f"versione {item['version']} {item['observed_at']} {item['world']}"
            )
        else:
            lines.append(
                f"- {item['source_id']} riga {item['line']} {item['sha256'][:12]} "
                f"{item['observed_at']} {item['world']}"
            )
    conflict = view.get("contradiction")
    if conflict:
        lines.extend(["", "Contraddizione non risolta:", conflict["older"], conflict["later"],
                      f"Stato corrente: {conflict['current']}"])
    lines.extend(["", view.get("limits") or ""])
    return "\n".join(lines)


class CandidateWindow:
    def __init__(self, candidate: KnowledgeCandidate):
        self.candidate = candidate
        self.root = tk.Tk()
        self.root.title("Jarvis candidato — Conoscenza NEXUS")
        self.root.geometry("820x680")
        self.page = tk.StringVar(value="knowledge")
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def _build(self) -> None:
        bar = ttk.Frame(self.root, padding=8)
        bar.pack(fill="x")
        ttk.Button(bar, text="Conversazione", command=self.show_chat).pack(side="left")
        ttk.Button(bar, text="Conoscenza NEXUS", command=self.show_knowledge).pack(side="left", padx=6)
        ttk.Label(bar, text="Finestra candidata. Il client attivo non viene sostituito.").pack(side="right")
        self.chat = ttk.Frame(self.root, padding=8)
        self.knowledge = ttk.Frame(self.root, padding=8)
        self.transcript = tk.Text(self.chat, wrap="word", height=24, state="disabled")
        self.transcript.pack(fill="both", expand=True)
        self.chat_entry = tk.Text(self.chat, height=3, wrap="word")
        self.chat_entry.pack(fill="x", pady=6)
        ttk.Button(self.chat, text="Tieni il messaggio", command=self.keep_message).pack(anchor="w")
        quick = ttk.Frame(self.knowledge)
        quick.pack(fill="x")
        for key, label in QUICK:
            ttk.Button(quick, text=label, command=lambda name=key: self.ask_quick(name)).pack(side="left", padx=2)
        self.question = tk.Text(self.knowledge, height=3, wrap="word")
        self.question.pack(fill="x", pady=6)
        actions = ttk.Frame(self.knowledge)
        actions.pack(fill="x")
        ttk.Button(actions, text="Chiedi", command=self.ask).pack(side="left")
        ttk.Button(actions, text="Riepilogo operativo", command=self.show_brief).pack(side="left", padx=6)
        ttk.Button(actions, text="Anteprima feed", command=self.show_feed).pack(side="left")
        self.answer = tk.Text(self.knowledge, wrap="word", state="disabled")
        self.answer.pack(fill="both", expand=True, pady=6)
        self.show_knowledge()

    def _set_answer(self, text: str) -> None:
        self.answer.configure(state="normal")
        self.answer.delete("1.0", "end")
        self.answer.insert("1.0", text)
        self.answer.configure(state="disabled")

    def _render_transcript(self) -> None:
        self.transcript.configure(state="normal")
        self.transcript.delete("1.0", "end")
        for item in self.candidate.transcript:
            who = "Tu" if item["role"] == "user" else "Jarvis candidato"
            self.transcript.insert("end", f"{who}\n{item['text']}\n\n")
        self.transcript.configure(state="disabled")

    def keep_message(self) -> None:
        self.candidate.note(self.chat_entry.get("1.0", "end"))
        self.chat_entry.delete("1.0", "end")
        self._render_transcript()

    def show_chat(self) -> None:
        self.knowledge.pack_forget()
        self.candidate.show_chat()
        self.chat.pack(fill="both", expand=True)
        self._render_transcript()

    def show_knowledge(self) -> None:
        self.chat.pack_forget()
        self.candidate.show_knowledge()
        self.knowledge.pack(fill="both", expand=True)

    def ask(self) -> None:
        self._set_answer(_format(self.candidate.ask(self.question.get("1.0", "end"))))

    def ask_quick(self, key: str) -> None:
        self._set_answer(_format(self.candidate.quick(key)))

    def show_brief(self) -> None:
        report = brief(self.candidate.index or {})
        lines = [
            f"Stato: {report['state']}. Non è lo stato live.",
            f"Ultimo aggiornamento delle fonti: {report['updated_at']}",
            f"Attività note: {', '.join(report['activities']) or 'UNKNOWN'}",
            f"Blocchi documentati: {len(report['blocks'])}",
            "Decisioni pendenti:",
        ]
        for item in report["pending_decisions"]:
            lines.append(f"- {item['id']}: {item['summary']}")
        if not report["pending_decisions"]:
            lines.append("- Nessuna nell'indice.")
        lines.extend(["", "Prossimo passo:", report["next_step"], "", "Fonti:"])
        for item in report["sources"]:
            lines.append(f"- {item['id']} versione {item['version']} {item['observed_at']}")
        self._set_answer("\n".join(lines))

    def show_feed(self) -> None:
        projected = feed_from_index(self.candidate.index or {})
        lines = ["Feed riutilizzabile. Nessun servizio live.", ""]
        for card in projected["cards"]:
            lines.append(f"- {card['title']}: {card['display_status']} ({card['evidence_level']})")
        self._set_answer("\n".join(lines))

    def close(self) -> None:
        self.candidate.close()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    try:
        index = build_index()
    except Exception:
        index = None
    CandidateWindow(KnowledgeCandidate(index)).run()
