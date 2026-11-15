"""Main-window knowledge tab. The connection stub does not call the gateway."""
from __future__ import annotations

from pathlib import Path

from jarvis_v1.desktop.session import DesktopSession
from jarvis_v1.desktop.window import JarvisWindow
from jarvis_v1.desktop.worktrees import format_worktrees, list_worktrees
from jarvis_v1.knowledge_pilot import build_index

ROOT = Path(__file__).resolve().parents[2]


def _session(home: Path) -> DesktopSession:
    session = DesktopSession(home, ROOT, ask=lambda *args, **kwargs: {"ok": False, "error": "ISOLATED"})

    def offline(probe=None):
        del probe
        return {"label": "Isolato", "reachable": False, "ollama_reachable": None,
                "chat_authenticated": False, "connect_ms": 0}

    session.connection = offline
    return session


def test_knowledge_tab_cites_sources_and_chat_stays(tmp_path):
    session = _session(tmp_path / "home")
    window = JarvisWindow(session)
    window.root.withdraw()
    try:
        from jarvis_v1.desk_knowledge.model import KnowledgeCandidate
        window._knowledge_candidate = KnowledgeCandidate(build_index())
        window.entry.insert("1.0", "messaggio locale")
        window.transcript.configure(state="normal")
        window.transcript.insert("1.0", "cronologia presente")
        window.transcript.configure(state="disabled")
        window.knowledge_entry.insert("1.0", "A che punto siamo con Jarvis?")
        window.ask_knowledge()
        shown = window.knowledge_text.get("1.0", "end")
        assert "HISTORICAL" in shown
        assert "86c5ac43" in shown
        assert "cronologia presente" in window.transcript.get("1.0", "end")
        window.knowledge_entry.delete("1.0", "end")
        window.knowledge_entry.insert("1.0", "Puoi leggere il Vault?")
        window.ask_knowledge()
        assert "negato" in window.knowledge_text.get("1.0", "end").casefold()
        window.show_brief()
        assert "Non è lo stato live" in window.knowledge_text.get("1.0", "end")
    finally:
        window.close()


def test_worktree_list_reads_names_only(monkeypatch):
    def fake_run(command, **kwargs):
        assert command[:3] == ["git", "worktree", "list"]
        class Result:
            returncode = 0
            stdout = "worktree C:/one\nHEAD abcdef1234567890\nbranch refs/heads/main\n\n"
            stderr = ""
        return Result()

    monkeypatch.setattr("jarvis_v1.desktop.worktrees.subprocess.run", fake_run)
    listed = list_worktrees(ROOT)
    assert listed["live"] is False
    assert listed["items"][0]["branch"] == "refs/heads/main"
    text = format_worktrees(ROOT)
    assert "sola lettura" in text
    assert "abcdef123456" in text
