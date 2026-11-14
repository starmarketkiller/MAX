"""Offline Jarvis window. It does not open the live gateway or the live profile."""
from __future__ import annotations

import time
from pathlib import Path

from jarvis_v1.desktop.session import DesktopSession
from jarvis_v1.desktop.window import JarvisWindow


def isolated_connection(probe=None) -> dict:
    del probe
    return {"label": "Collaudo isolato. Nessun gateway.", "reachable": False,
            "ollama_reachable": None, "chat_authenticated": False, "connect_ms": 0}


def isolated_reader(text: str, history, is_cancelled):
    del history, is_cancelled
    if "lenta" in (text or "").casefold():
        time.sleep(1.5)
        return {"ok": True, "text": "QUESTA NON DEVE ENTRARE", "state": "COMPLETED",
                "reason": "MODEL_DONE"}
    return {"ok": True, "text": "Risposta di prova, senza modello.", "state": "COMPLETED",
            "reason": "MODEL_DONE"}


def main() -> None:
    repo = Path(__file__).resolve().parents[3]
    home = repo / "NEXUS_JARVIS_WAVE09" / "candidate-home"
    session = DesktopSession(home, repo, ask=lambda *args, **kwargs: {"ok": False, "error": "ISOLATED"})
    session.reply_deadline_s = 0.4
    session.connection = isolated_connection
    session.stream_reader = isolated_reader
    window = JarvisWindow(session)
    window.root.title("Jarvis isolato — collaudo")
    window.run()


if __name__ == "__main__":
    main()
