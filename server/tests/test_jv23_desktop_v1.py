"""JV-23 desktop client. Synthetic cases stay offline. The window is built and closed."""
import json
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from jarvis_v1.desktop.notifications import WINDOWS_TOAST_ENABLED, NotificationLog
from jarvis_v1.desktop.permissions import decide
from jarvis_v1.desktop.session import DesktopSession
from jarvis_v1.desktop.status_view import format_status
from jarvis_v1.desktop.window import JarvisWindow, wait_progress

ROOT = Path(__file__).resolve().parents[2]


def _session(tmp_path, ask=None) -> DesktopSession:
    return DesktopSession(tmp_path / "home", ROOT, ask=ask)


def test_wait_progress_counts_seconds_without_claiming_a_token():
    text = wait_progress(12)
    assert "Tempo di attesa: 12 s." in text
    assert "Sto preparando la risposta" in text
    assert "token" not in text.lower()
    assert wait_progress(-3).endswith("0 s.")


def test_window_opens_and_closes(tmp_path):
    session = _session(tmp_path, ask=lambda *args, **kwargs: {"ok": True, "reply": "pronta", "latency_ms": 1})
    window = JarvisWindow(session)
    window.root.update()
    assert window.root.title() == "Jarvis"
    assert window.send_button["text"] == "Invia"
    window.close()


def test_send_and_history_reopen(tmp_path):
    calls = []

    def ask(text, history, timeout=None, channel=None):
        calls.append((text, channel))
        return {"ok": True, "reply": "Posso rispondere in questa finestra.", "latency_ms": 5}

    session = _session(tmp_path, ask=ask)
    result = session.send("Ciao, sei qui?")
    assert result["ok"] is True
    assert result["reply"].startswith("Posso")
    assert result["first_token_ms"] is None
    reopened = DesktopSession(session.home, ROOT, ask=ask)
    assert reopened.history[0]["text"] == "Ciao, sei qui?"
    assert reopened.history[1]["role"] == "assistant"
    assert calls and calls[0] == ("Ciao, sei qui?", "desktop")


def test_gateway_down_ollama_down_and_timeout(tmp_path):
    down = _session(tmp_path, ask=lambda *a, **k: {"ok": False, "error": "GATEWAY_CONNECT_ERROR", "latency_ms": 3})
    refused = down.send("ciao")
    assert refused["ok"] is False
    assert "non raggiungibile" in refused["message"].lower()

    ollama = format_status({"limits": [], "facts": [{
        "subject": "local_gateway", "verification": "verified",
        "reachable": True, "ollama_reachable": False}]})
    assert "Ollama: non raggiungibile" in ollama

    timed = _session(tmp_path / "t", ask=lambda *a, **k: {"ok": False, "error": "GATEWAY_TIMEOUT", "latency_ms": 9})
    result = timed.send("ciao")
    assert "Tempo scaduto" in result["message"] or "tempo" in result["message"].lower()


def test_queue_absent_is_not_a_failure_and_reported_is_not_verified():
    text = format_status({
        "limits": ["QUEUE_ABSENT"],
        "facts": [
            {"subject": "missions", "verification": "verified", "reason": "QUEUE_ABSENT"},
            {"subject": "next_steps", "verification": "reported", "state": "REPORTED"},
        ],
    })
    assert "QUEUE_ABSENT" in text
    assert "non è una missione fallita" in text
    assert "risultato attestato" in text
    assert "FAILED" not in text


def test_profile_stays_unknown_until_manual_save(tmp_path):
    session = _session(tmp_path, ask=lambda *a, **k: {"ok": True, "reply": "ok", "latency_ms": 1})
    profile = session.profile.load()
    for name in ("preferences", "goals", "tools", "projects"):
        assert profile["categories"][name]["verification"] == "UNKNOWN"
    session.send("Il mio obiettivo è diventare pilota e la mia password è segreta.")
    again = session.profile.load()
    assert again["categories"]["goals"]["verification"] == "UNKNOWN"
    saved = session.perform("update_confirmed_preference", explicit=True,
                            payload={"category": "goals", "value": "Imparare a usare Jarvis"})
    assert saved["ok"] is True
    assert session.profile.load()["categories"]["goals"]["verification"] == "CONFIRMED"
    cleared = session.perform("update_confirmed_preference", explicit=True,
                              payload={"category": "goals", "value": "  "})
    assert cleared["verification"] == "UNKNOWN"


def test_unauthorized_actions_never_run(tmp_path):
    session = _session(tmp_path)
    for action in ("push", "send_email", "payment", "install", "windows_config",
                   "cloud_provider", "start_real_agent", "trading", "start_dispatcher", "read_vault"):
        result = session.perform(action, explicit=True)
        assert result["ok"] is False
        assert result["reason"] == "always_denied"
    silent = session.perform("create_local_reminder", explicit=False,
                             payload={"title": "x", "when": "domani"})
    assert silent["reason"] == "explicit_authorization_required"
    assert not (session.home / "reminders.json").exists()


def test_emergency_stop_blocks_chat_and_does_not_import_dispatcher(tmp_path):
    called = []
    session = _session(tmp_path, ask=lambda *a, **k: called.append(1) or {"ok": True, "reply": "no"})
    message = session.engage_stop()
    assert "esterni" in message
    result = session.send("ciao")
    assert result["error"] == "EMERGENCY_STOP"
    assert called == []
    assert "orchestrator_v1.core.dispatcher" not in sys.modules
    prepared = session.perform("prepare_synthetic_task", explicit=True, payload={"title": "sintetica"})
    assert prepared["ok"] is False


def test_local_reminder_notification_is_not_a_windows_toast(tmp_path):
    session = _session(tmp_path)
    created = session.perform("create_local_reminder", explicit=True,
                              payload={"title": "Bere acqua", "when": "oggi"})
    assert created["ok"] is True
    assert created["windows_delivered"] is False
    assert WINDOWS_TOAST_ENABLED is False
    toast = NotificationLog(session.home / "notifications.json").deliver_windows_toast("a", "b")
    assert toast["delivered"] is False
    assert toast["reason"] == "WINDOWS_TOAST_DISABLED"


def test_desktop_sources_do_not_call_cloud_or_dispatcher():
    folder = SERVER / "jarvis_v1" / "desktop"
    text = "\n".join(path.read_text(encoding="utf-8") for path in folder.glob("*.py"))
    for banned in ("api.openai.com", "generativelanguage.googleapis.com", "api.telegram.org",
                   "DurableQueueDispatcher", "start_dispatcher("):
        assert banned not in text


def test_cancel_discards_a_late_reply(tmp_path):
    holder = {}

    def ask(text, history, timeout=None, channel=None):
        holder["session"].cancel_wait()
        return {"ok": True, "reply": "troppo tardi", "latency_ms": 1}

    session = _session(tmp_path, ask=ask)
    holder["session"] = session
    result = session.send("ciao")
    assert result["error"] == "CANCELLED"
    assert "troppo tardi" not in json.dumps(result["history"])


def test_status_read_uses_the_real_skill_without_writing_the_queue(tmp_path):
    before = (ROOT / "server" / "orchestrator_v1" / "runtime_state" / "task_queue_v1.json").exists()
    session = _session(tmp_path)
    text = session.status_text(health_probe=lambda timeout_s: {"reachable": True, "ollama_reachable": True})
    after = (ROOT / "server" / "orchestrator_v1" / "runtime_state" / "task_queue_v1.json").exists()
    assert before is after
    assert "QUEUE_ABSENT" in text or "Missioni:" in text
    denied = decide("merge", explicit=True, autonomy_level=2, verification="CONFIRMED", emergency_stop=False)
    assert denied.allowed is False
