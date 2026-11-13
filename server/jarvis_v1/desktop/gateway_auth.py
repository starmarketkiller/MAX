"""Choose the desktop gateway file from an explicit allowlist.

The token stays inside the existing loader. This module returns only a status
code and a fixed sentence.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from jarvis_v1.local_chat_cli import TOKEN_ENV, load_local_gateway_env

EXPLICIT_ENV_VAR = "NEXUS_DESKTOP_GATEWAY_ENV"
AUTHORIZED_MAIN_ENV = Path(r"C:\Users\User\ClaudeWork\MAX\LocalBridge\.env")

AUTH_MESSAGE = {
    "ready": "Chat autenticata.",
    "absent": "Chat non autenticata: file di configurazione assente.",
    "unreadable": "Chat non autenticata: file di configurazione non leggibile.",
    "token_missing": "Chat non autenticata: token assente nel file autorizzato.",
    "unauthorized_path": "Chat non autenticata: percorso non autorizzato.",
    "not_loaded": "Chat non autenticata.",
}


def allowlist(repo_root: Path, main_env: Path = AUTHORIZED_MAIN_ENV) -> tuple[Path, ...]:
    local = Path(repo_root) / "LocalBridge" / ".env"
    ordered = (local, Path(main_env))
    seen = set()
    allowed = []
    for path in ordered:
        key = _path_key(path)
        if key in seen:
            continue
        seen.add(key)
        allowed.append(path)
    return tuple(allowed)


def explicit_path(argv: list[str] | None = None, environ: dict | None = None) -> Path | None:
    arguments = sys.argv if argv is None else argv
    if len(arguments) > 1 and arguments[1].strip():
        return Path(arguments[1])
    values = os.environ if environ is None else environ
    configured = values.get(EXPLICIT_ENV_VAR, "").strip()
    if configured:
        return Path(configured)
    return None


def activate_desktop_gateway(repo_root: Path, *, explicit: Path | None = None,
                             allowed: tuple[Path, ...] | None = None,
                             environ: dict | None = None,
                             reader=None) -> dict:
    chosen = _select(repo_root, explicit=explicit, allowed=allowed, environ=environ, reader=reader)
    if chosen["status"] != "ready":
        return _public(chosen["status"], chosen["source"])
    os.environ.pop("JARVIS_MINISTRAL_GATEWAY_TOKEN", None)
    load_local_gateway_env(chosen["path"])
    if not os.environ.get("JARVIS_MINISTRAL_GATEWAY_TOKEN"):
        return _public("token_missing", chosen["source"])
    return _public("ready", chosen["source"])


def _select(repo_root: Path, *, explicit: Path | None, allowed: tuple[Path, ...] | None,
            environ: dict | None, reader) -> dict:
    permitted = allowlist(repo_root) if allowed is None else tuple(allowed)
    configured = explicit if explicit is not None else explicit_path(argv=[], environ=environ)
    if configured is not None:
        match = _match(configured, permitted)
        if match is None:
            return {"status": "unauthorized_path", "source": "explicit", "path": None}
        return {**_classify(match, reader), "source": "explicit", "path": match}
    local = _match(Path(repo_root) / "LocalBridge" / ".env", permitted)
    if local is not None and local.is_file():
        return {**_classify(local, reader), "source": "worktree", "path": local}
    main = _main_candidate(permitted, repo_root)
    if main is not None and main.is_file():
        return {**_classify(main, reader), "source": "authorized_main", "path": main}
    return {"status": "absent", "source": "none", "path": None}


def _main_candidate(permitted: tuple[Path, ...], repo_root: Path) -> Path | None:
    local_key = _path_key(Path(repo_root) / "LocalBridge" / ".env")
    for path in permitted:
        if _path_key(path) != local_key:
            return path
    return None


def _classify(path: Path, reader) -> dict:
    if not path.is_file():
        return {"status": "absent"}
    read = reader or _read
    try:
        text = read(path)
    except OSError:
        return {"status": "unreadable"}
    if not isinstance(text, str) or not _has_token(text):
        return {"status": "token_missing"}
    return {"status": "ready"}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _has_token(text: str) -> bool:
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        if key.strip() == TOKEN_ENV and value.strip().strip('"').strip("'"):
            return True
    return False


def _match(path: Path, permitted: tuple[Path, ...]) -> Path | None:
    key = _path_key(path)
    for candidate in permitted:
        if _path_key(candidate) == key:
            return candidate
    return None


def _path_key(path: Path) -> str:
    return os.path.normcase(os.path.abspath(path))


def _public(status: str, source: str) -> dict:
    return {"status": status, "source": source, "message": AUTH_MESSAGE.get(status, AUTH_MESSAGE["not_loaded"])}
