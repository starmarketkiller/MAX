"""Timeout seal and markdown save. The connection stub never calls the gateway."""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from jarvis_v1.desktop.session import DesktopSession
from jarvis_v1.desktop.window import JarvisWindow

ROOT = Path(__file__).resolve().parents[2]


def isolated_connection(probe=None) -> dict:
    del probe
    return {"label": "Collaudo isolato. Nessun gateway.", "reachable": False,
            "ollama_reachable": None, "chat_authenticated": False, "connect_ms": 0}


def _session(home: Path) -> DesktopSession:
    session = DesktopSession(home, ROOT, ask=lambda *args, **kwargs: {"ok": False, "error": "ISOLATED"})
    session.connection = isolated_connection
    return session


def _reader(text, history, is_cancelled):
    del history, is_cancelled
    if text == "lenta":
        time.sleep(0.6)
        return {"ok": True, "text": "NON DEVE COMPARIRE", "state": "COMPLETED", "reason": "MODEL_DONE"}
    return {"ok": True, "text": "seconda pronta", "state": "COMPLETED", "reason": "MODEL_DONE"}


def test_deadline_times_out_and_a_late_reply_cannot_enter(tmp_path):
    session = _session(tmp_path / "home")
    first = session.send_stream("lenta", _reader, deadline_s=0.15)
    assert first["state"] == "TIMEOUT"
    assert first["reason"] == "DEADLINE"
    assert session.history[-1]["partial"] is True
    assert "NON DEVE COMPARIRE" not in json.dumps(session.history)
    late = session.commit_turn(first["request_id"], "NON DEVE COMPARIRE", "COMPLETED", reason="MODEL_DONE")
    assert late["stored"] == "duplicate_ignored"
    second = session.send_stream("dopo", _reader, deadline_s=0.15)
    assert second["state"] == "COMPLETED"
    assert session.history[-1]["text"] == "seconda pronta"
    time.sleep(0.7)
    rendered = json.dumps(session.history)
    assert "NON DEVE COMPARIRE" not in rendered
    assert rendered.index("seconda pronta") > rendered.index("DEADLINE")


def _pump(window) -> None:
    window._worker.join(2)
    time.sleep(0.3)
    window.root.update()


def test_window_shows_timeout_then_accepts_the_next_message(tmp_path):
    session = _session(tmp_path / "home")
    session.reply_deadline_s = 0.15
    session.stream_reader = _reader
    window = JarvisWindow(session)
    window.root.withdraw()
    try:
        window.entry.insert("1.0", "lenta")
        window.send()
        _pump(window)
        shown = window.transcript.get("1.0", "end")
        assert "tempo scaduto" in shown
        assert "DEADLINE" in shown
        assert str(window.send_button["state"]) == "normal"
        window.entry.insert("1.0", "dopo")
        window.send()
        _pump(window)
        shown = window.transcript.get("1.0", "end")
        assert "seconda pronta" in shown
        time.sleep(0.7)
        window.root.update()
        assert "NON DEVE COMPARIRE" not in window.transcript.get("1.0", "end")
        window.entry.insert("1.0", "Salva questa risposta in un file Markdown")
        window.send()
        window.root.update()
        shown = window.transcript.get("1.0", "end")
        saved = list((tmp_path / "home" / "saved-replies").glob("*.md"))
        assert len(saved) == 1
        assert str(saved[0]) in shown
        assert saved[0].read_text(encoding="utf-8") == "# Risposta Jarvis\n\nseconda pronta\n"
    finally:
        window.close()


def test_markdown_save_writes_then_reports_the_path(tmp_path):
    session = _session(tmp_path / "home")
    session.history.append({"role": "assistant", "text": "Risposta di prova, senza modello.",
                            "state": "COMPLETED", "partial": False})
    saved = session.save_last_reply_markdown()
    assert saved["written"] is True
    path = Path(saved["path"])
    assert path.is_file()
    assert saved["message"].endswith(str(path))
    assert path.read_text(encoding="utf-8") == "# Risposta Jarvis\n\nRisposta di prova, senza modello.\n"
    missing = _session(tmp_path / "empty")
    refused = missing.save_last_reply_markdown()
    assert refused["written"] is False and refused["path"] is None
    assert "Non c'è una risposta" in refused["message"]


def test_write_error_is_visible_and_existing_file_is_kept(tmp_path, monkeypatch):
    session = _session(tmp_path / "home")
    session.history.append({"role": "assistant", "text": "da tenere", "state": "COMPLETED", "partial": False})

    def explode(*_args, **_kwargs):
        raise PermissionError("cartella bloccata")

    monkeypatch.setattr("jarvis_v1.desktop.session.os.open", explode)
    failed = session.save_last_reply_markdown()
    assert failed["written"] is False and failed["path"] is None
    assert "Scrittura non riuscita" in failed["message"]
    assert "Risposta salvata" not in failed["message"]
    assert list((tmp_path / "home" / "saved-replies").glob("*.md")) == []

    monkeypatch.undo()
    keeper = _session(tmp_path / "keep")
    keeper.history.append({"role": "assistant", "text": "prima", "state": "COMPLETED", "partial": False})

    class Fixed:
        hex = "fisso"

    monkeypatch.setattr(uuid, "uuid4", lambda: Fixed())
    first = keeper.save_last_reply_markdown()
    target = Path(first["path"])
    before = target.read_text(encoding="utf-8")
    keeper.history.append({"role": "assistant", "text": "seconda", "state": "COMPLETED", "partial": False})
    second = keeper.save_last_reply_markdown()
    assert second["written"] is False and second["path"] is None
    assert "non è stato modificato" in second["message"]
    assert target.read_text(encoding="utf-8") == before
    assert "seconda" not in before


def test_live_window_has_no_short_deadline():
    text = (ROOT / "server" / "jarvis_v1" / "desktop" / "window.py").read_text(encoding="utf-8")
    assert "reply_deadline_s" in text
    assert "0.4" not in text
    assert "0.15" not in text
