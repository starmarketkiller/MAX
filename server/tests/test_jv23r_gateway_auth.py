"""JV-23R desktop gateway file selection. These tests never open the real .env."""
import json
import os
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))

from jarvis_v1.desktop.gateway_auth import (
    AUTHORIZED_MAIN_ENV,
    EXPLICIT_ENV_VAR,
    activate_desktop_gateway,
    allowlist,
    explicit_path,
)
from jarvis_v1.desktop.session import DesktopSession
from jarvis_v1.local_chat_cli import TOKEN_ENV

ROOT = Path(__file__).resolve().parents[2]
SECRET = "synthetic-desktop-token"


@pytest.fixture(autouse=True)
def clear_gateway_env(monkeypatch):
    monkeypatch.delenv("JARVIS_MINISTRAL_GATEWAY_TOKEN", raising=False)
    monkeypatch.delenv(TOKEN_ENV, raising=False)
    monkeypatch.delenv(EXPLICIT_ENV_VAR, raising=False)


def _write(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def _online(_timeout):
    return {"reachable": True, "ollama_reachable": True}


def _offline(_timeout):
    return {"reachable": False, "ollama_reachable": None}


def test_allowlist_names_only_the_two_authorized_files():
    allowed = allowlist(ROOT)
    keys = {os.path.normcase(os.path.abspath(path)) for path in allowed}
    assert os.path.normcase(os.path.abspath(AUTHORIZED_MAIN_ENV)) in keys
    assert os.path.normcase(os.path.abspath(ROOT / "LocalBridge" / ".env")) in keys
    assert len(allowed) == 2
    assert "gitdir" not in (SERVER / "jarvis_v1" / "desktop" / "gateway_auth.py").read_text(encoding="utf-8")


def test_explicit_argument_wins_over_the_env_var_and_the_worktree(tmp_path):
    worktree = _write(tmp_path / "repo" / "LocalBridge" / ".env", f"{TOKEN_ENV}=worktree-token\n")
    chosen = _write(tmp_path / "chosen.env", f"{TOKEN_ENV}={SECRET}\n")
    argv = ["desktop", str(chosen)]
    assert explicit_path(argv, {EXPLICIT_ENV_VAR: str(worktree)}) == chosen
    result = activate_desktop_gateway(
        tmp_path / "repo", explicit=chosen, allowed=(worktree, chosen), environ={})
    assert result["status"] == "ready"
    assert result["source"] == "explicit"
    assert os.environ["JARVIS_MINISTRAL_GATEWAY_TOKEN"] == SECRET


def test_worktree_file_is_used_when_no_explicit_path_is_configured(tmp_path):
    repo = tmp_path / "repo"
    local = _write(repo / "LocalBridge" / ".env", f"{TOKEN_ENV}={SECRET}\n")
    main = _write(tmp_path / "main.env", f"{TOKEN_ENV}=other-token\n")
    result = activate_desktop_gateway(repo, allowed=(local, main), environ={})
    assert result["status"] == "ready"
    assert result["source"] == "worktree"
    assert os.environ["JARVIS_MINISTRAL_GATEWAY_TOKEN"] == SECRET


def test_authorized_main_file_is_used_when_the_worktree_file_is_absent(tmp_path):
    repo = tmp_path / "repo"
    local = repo / "LocalBridge" / ".env"
    main = _write(tmp_path / "main.env", f"{TOKEN_ENV}={SECRET}\n")
    result = activate_desktop_gateway(repo, allowed=(local, main), environ={})
    assert result["status"] == "ready"
    assert result["source"] == "authorized_main"
    assert os.environ["JARVIS_MINISTRAL_GATEWAY_TOKEN"] == SECRET


def test_absent_file_is_not_replaced_by_an_arbitrary_file(tmp_path):
    missing = tmp_path / "missing.env"

    def forbid(_path):
        raise AssertionError("the missing file must not be opened")

    result = activate_desktop_gateway(
        tmp_path / "repo", explicit=missing, allowed=(missing,), environ={}, reader=forbid)
    assert result["status"] == "absent"
    assert "assente" in result["message"]
    assert "JARVIS_MINISTRAL_GATEWAY_TOKEN" not in os.environ


def test_unreadable_file_stays_unauthenticated(tmp_path):
    path = _write(tmp_path / "locked.env", f"{TOKEN_ENV}={SECRET}\n")

    def deny(_path):
        raise PermissionError("denied")

    result = activate_desktop_gateway(
        tmp_path / "repo", explicit=path, allowed=(path,), environ={}, reader=deny)
    assert result["status"] == "unreadable"
    assert SECRET not in result["message"]
    assert "denied" not in result["message"]
    assert "JARVIS_MINISTRAL_GATEWAY_TOKEN" not in os.environ


def test_missing_token_is_reported_without_loading_another_value(tmp_path):
    path = _write(tmp_path / "empty.env", "OTHER=1\n")
    result = activate_desktop_gateway(
        tmp_path / "repo", explicit=path, allowed=(path,), environ={})
    assert result["status"] == "token_missing"
    blank = _write(path, f"{TOKEN_ENV}=\n")
    blank_result = activate_desktop_gateway(
        tmp_path / "repo", explicit=blank, allowed=(blank,), environ={})
    assert blank_result["status"] == "token_missing"
    assert "JARVIS_MINISTRAL_GATEWAY_TOKEN" not in os.environ


def test_unauthorized_path_is_not_read_even_if_a_worktree_file_exists(tmp_path):
    repo = tmp_path / "repo"
    local = _write(repo / "LocalBridge" / ".env", f"{TOKEN_ENV}={SECRET}\n")
    evil = _write(tmp_path / "evil.env", f"{TOKEN_ENV}={SECRET}\n")

    def forbid(_path):
        raise AssertionError("an unauthorized file must not be opened")

    result = activate_desktop_gateway(
        repo, explicit=evil, allowed=(local,), environ={}, reader=forbid)
    assert result["status"] == "unauthorized_path"
    assert SECRET not in json.dumps(result)
    assert "JARVIS_MINISTRAL_GATEWAY_TOKEN" not in os.environ


def test_gateway_offline_is_not_described_as_chat_ready(tmp_path):
    session = DesktopSession(tmp_path / "home", ROOT)
    session.chat_auth = "ready"
    info = session.connection(_offline)
    assert info["chat_authenticated"] is True
    assert info["reachable"] is False
    assert info["label"].startswith("Gateway non raggiungibile")
    assert "Chat pronta" not in info["label"]


def test_reachable_gateway_without_authentication_is_not_chat_ready(tmp_path):
    session = DesktopSession(tmp_path / "home", ROOT)
    session.chat_auth = "token_missing"
    info = session.connection(_online)
    assert info["reachable"] is True
    assert info["chat_authenticated"] is False
    assert info["label"].startswith("Gateway raggiungibile")
    assert "chat non autenticata" in info["label"]
    assert info["label"] != "Chat pronta"


def test_ready_file_shows_chat_pronta_and_hides_the_token(tmp_path):
    path = _write(tmp_path / "authorized.env", f"{TOKEN_ENV}={SECRET}\n")
    result = activate_desktop_gateway(
        tmp_path / "repo", explicit=path, allowed=(path,), environ={})
    session = DesktopSession(tmp_path / "home", ROOT, ask=lambda *args, **kwargs: {
        "ok": True, "reply": "pronta", "latency_ms": 1})
    session.chat_auth = result["status"]
    info = session.connection(_online)
    sent = session.send("ciao")
    diag = (session.home / "diag.jsonl").read_text(encoding="utf-8")
    visible = json.dumps({"result": result, "info": info, "sent": sent, "diag": diag}, ensure_ascii=True)
    assert result["status"] == "ready"
    assert info["label"] == "Chat pronta"
    assert info["chat_authenticated"] is True
    assert SECRET not in visible
    session.chat_auth = SECRET
    hidden = session.connection(_online)
    assert SECRET not in hidden["label"]
    assert hidden["chat_authenticated"] is False


def test_launcher_passes_the_authorized_path_and_not_a_token():
    text = (ROOT / "JarvisDesktop.vbs").read_text(encoding="utf-8")
    assert r"C:\Users\User\ClaudeWork\MAX\LocalBridge\.env" in text
    assert TOKEN_ENV not in text
    assert "gitdir" not in text
