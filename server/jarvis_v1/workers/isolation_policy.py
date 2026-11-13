"""Decide whether a future Aider worker may touch a path.

A virtualenv is not a sandbox. This module does not create a Windows account,
does not launch Aider, and does not read the Vault.
"""
from __future__ import annotations

import os
from pathlib import Path


def _key(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def classify_path(path, *, synthetic_root, home, vault, real_repo) -> dict:
    candidate = Path(path)
    root = Path(synthetic_root)
    if not root.is_absolute():
        return {"allowed": False, "reason": "synthetic_root_not_absolute"}
    name = candidate.name.casefold()
    if name in {".env", ".env.local"} or name.endswith(".env"):
        return {"allowed": False, "reason": "secret_file"}
    for label, forbidden in (("vault", Path(vault)), ("real_repo", Path(real_repo))):
        if _inside(candidate, forbidden) or _key(candidate) == _key(forbidden):
            return {"allowed": False, "reason": label}
    inside_root = _inside(candidate, root)
    inside_home = _inside(candidate, Path(home)) or _key(candidate) == _key(Path(home))
    if inside_root:
        reason = "inside_synthetic_copy_same_user" if inside_home else "inside_synthetic_copy"
        return {"allowed": True, "reason": reason, "os_isolated": False}
    if inside_home:
        return {"allowed": False, "reason": "home"}
    return {"allowed": False, "reason": "outside_synthetic_root"}


def network_allowed(profile: dict) -> bool:
    return bool(profile.get("network") is True and profile.get("network_authorized") is True)


def child_allowed(executable: str, profile: dict) -> dict:
    authorized = {item.casefold() for item in profile.get("authorized_children") or []}
    if Path(executable).name.casefold() not in authorized:
        return {"allowed": False, "reason": "child_not_authorized"}
    return {"allowed": True, "reason": "authorized_child"}


def virtualenv_is_sandbox(marker: dict) -> bool:
    """A venv path, prefix, or interpreter never counts as isolation."""
    del marker
    return False


def patch_state(digest: str, authorization: dict | None) -> str:
    if not authorization:
        return "PROPOSED"
    if authorization.get("digest") == digest and authorization.get("approved_by"):
        return "AUTHORIZED"
    return "PROPOSED"
