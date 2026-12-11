"""Risoluzione del Vault canonico per worktree collegati (MASTER-UNIFICATION-01): un solo Vault, niente copie."""
from __future__ import annotations

from jarvis_v1 import vault_context as vc

from admission_helper import module_admission  # noqa: E402
ADM = module_admission()   # Round O: ammissione autenticata reale (claim di una missione), non un'etichetta


def _layout(tmp_path, with_main_vault=True):
    main = tmp_path / "MAX"
    (main / ".git" / "worktrees" / "wt1").mkdir(parents=True)
    if with_main_vault:
        (main / "vault" / "04-System").mkdir(parents=True)
    wt = tmp_path / "agent_wt"
    (wt / "vault").mkdir(parents=True)
    (wt / ".git").write_text(f"gitdir: {(main / '.git' / 'worktrees' / 'wt1').as_posix()}\n", encoding="utf-8")
    return main, wt


def test_explicit_env_wins(tmp_path, monkeypatch):
    main, wt = _layout(tmp_path)
    monkeypatch.setattr(vc, "ROOT", wt)
    monkeypatch.setenv("NEXUS_KNOWLEDGE_ROOT", str(tmp_path / "x"))
    assert vc.vault_resolution() == (tmp_path / "x" / "vault", "NEXUS_KNOWLEDGE_ROOT")


def test_linked_worktree_reads_the_main_checkout_vault(tmp_path, monkeypatch):
    main, wt = _layout(tmp_path)
    monkeypatch.delenv("NEXUS_KNOWLEDGE_ROOT", raising=False)
    monkeypatch.setattr(vc, "ROOT", wt)
    path, rule = vc.vault_resolution()
    assert rule == "main_worktree_vault" and path.resolve() == (main / "vault").resolve()
    assert vc.vault_root() == path


def test_falls_back_to_local_vault_when_main_has_none_or_no_worktree(tmp_path, monkeypatch):
    main, wt = _layout(tmp_path, with_main_vault=False)
    monkeypatch.delenv("NEXUS_KNOWLEDGE_ROOT", raising=False)
    monkeypatch.setattr(vc, "ROOT", wt)
    assert vc.vault_resolution() == (wt / "vault", "checkout_local_vault")
    plain = tmp_path / "plain"
    (plain / "vault").mkdir(parents=True)
    monkeypatch.setattr(vc, "ROOT", plain)
    assert vc.vault_resolution() == (plain / "vault", "checkout_local_vault")


def test_main_checkout_itself_is_not_redirected(tmp_path, monkeypatch):
    main, wt = _layout(tmp_path)
    monkeypatch.delenv("NEXUS_KNOWLEDGE_ROOT", raising=False)
    monkeypatch.setattr(vc, "ROOT", main)
    assert vc.vault_resolution() == (main / "vault", "checkout_local_vault")
