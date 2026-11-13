"""JV-26 path policy. It does not launch Aider or read a real Vault."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_v1.workers.isolation_policy import (
    child_allowed, classify_path, network_allowed, patch_state, virtualenv_is_sandbox,
)


def boundary(tmp_path):
    root = tmp_path / "synthetic"
    home = tmp_path / "home"
    vault = tmp_path / "vault"
    repo = tmp_path / "MAX"
    for path in (root, home, vault, repo):
        path.mkdir()
    return root, home, vault, repo


def test_synthetic_file_is_allowed_and_escape_home_vault_and_repo_are_not(tmp_path):
    root, home, vault, repo = boundary(tmp_path)
    allowed = root / "average.py"
    allowed.write_text("x", encoding="utf-8")
    decision = classify_path(allowed, synthetic_root=root, home=home, vault=vault, real_repo=repo)
    assert decision["allowed"] is True
    escaped = root / ".." / "outside.txt"
    assert classify_path(escaped, synthetic_root=root, home=home, vault=vault, real_repo=repo)["reason"] == "outside_synthetic_root"
    assert classify_path(home / "notes.txt", synthetic_root=root, home=home, vault=vault, real_repo=repo)["reason"] == "home"
    assert classify_path(vault / "secret.md", synthetic_root=root, home=home, vault=vault, real_repo=repo)["reason"] == "vault"
    assert classify_path(repo / "LocalBridge" / ".env", synthetic_root=root, home=home, vault=vault, real_repo=repo)["allowed"] is False


def test_secret_name_network_child_and_patch_are_separate_from_a_venv(tmp_path):
    root, home, vault, repo = boundary(tmp_path)
    secret = root / ".env"
    secret.write_text("x", encoding="utf-8")
    assert classify_path(secret, synthetic_root=root, home=home, vault=vault, real_repo=repo)["reason"] == "secret_file"
    assert network_allowed({"network": True, "network_authorized": False}) is False
    assert network_allowed({"network": True, "network_authorized": True}) is True
    assert child_allowed("git.exe", {"authorized_children": ["git.exe"]})["allowed"] is True
    assert child_allowed("cmd.exe", {"authorized_children": ["git.exe"]})["allowed"] is False
    assert virtualenv_is_sandbox({"prefix": str(root / "venv")}) is False
    assert patch_state("abc", None) == "PROPOSED"
    assert patch_state("abc", {"digest": "other", "approved_by": "owner"}) == "PROPOSED"
    assert patch_state("abc", {"digest": "abc", "approved_by": "owner"}) == "AUTHORIZED"
