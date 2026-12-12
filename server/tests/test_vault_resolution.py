"""Risoluzione del Vault canonico per worktree collegati (MASTER-UNIFICATION-01): un solo Vault, niente copie."""
from __future__ import annotations

import hashlib
import os
import time
from pathlib import Path

import pytest

from jarvis_v1 import principal_admission as pa
from jarvis_v1 import service_credential as sc
from jarvis_v1 import service_delegation as sd
from jarvis_v1 import vault_context as vc
from jarvis_v1.operational_cycle import OperationalCycle, _knowledge

from admission_helper import module_admission  # noqa: E402
ADM = module_admission()   # Round O: ammissione autenticata reale (claim di una missione), non un'etichetta

# Test di Cursor AO08 (d7dc00a2) che legge il Vault OPERATIVO (sola lettura). La ricomposizione richiede un Vault sintetico: il test e' conservato,
# adattato all'ammissione F03 (principal esplicito) e abilitabile solo con questo opt-in; l'equivalente sintetico gira sempre.
OPERATIONAL_VAULT_OPT_IN = "NEXUS_ALLOW_OPERATIONAL_VAULT_TESTS"
CANONICAL = Path(r"C:\Users\User\ClaudeWork\MAX\vault")


def _service_credential(tmp_path):
    """Delega di servizio reale emessa da una sessione owner (Round Q02): mai una stringa o l'ambiente."""
    now = time.time()
    owner = pa.admit_from_session("jwt", lambda tok: {"sub": pa.configured_owner_user(), "jti": "J-vr", "exp": now + 600}, kinds=["vault"])
    store = sd.DelegationStore(tmp_path / "delegations.json")
    iss = sd.issue(store, owner, service_id="jarvis-svc", kinds=["vault", "skills", "legacy_index"], ttl_s=300)
    return sc.ServiceCredential(store, iss.secret, kinds=("vault",))


def _mission_over(tmp_path, knowledge_path):
    fixture = tmp_path / "fixture.txt"
    fixture.write_text("canonical-link\n", encoding="utf-8")
    cycle = OperationalCycle(
        queue_path=tmp_path / "queue.json", ledger_path=tmp_path / "ledger.jsonl",
        checkpoint_path=tmp_path / "checkpoint.json", delivery_root=tmp_path / "consegne",
        service_credential=_service_credential(tmp_path))
    return cycle.run({
        "mission_id": "NEXUS-CANON-LINK", "task_id": "TASK_CANON_LINK",
        "title": "Hash a fixture", "objective": "PC-OPT-01",
        "fixture": str(fixture),
        "expected_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
        "knowledge_path": str(knowledge_path),
    })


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


@pytest.mark.skipif(os.environ.get(OPERATIONAL_VAULT_OPT_IN) != "1",
                    reason="legge il Vault operativo (sola lettura): saltato nella ricomposizione, che usa un Vault sintetico. "
                           "Test di Cursor AO08 conservato e adattato all'ammissione F03; abilitare con " + OPERATIONAL_VAULT_OPT_IN + "=1")
def test_isolated_mission_reads_the_canonical_vault_without_a_manual_path(tmp_path, monkeypatch):
    monkeypatch.delenv("NEXUS_KNOWLEDGE_ROOT", raising=False)
    resolved, rule = vc.vault_resolution()
    assert rule == "main_worktree_vault"
    assert resolved.resolve() == CANONICAL.resolve()
    assert resolved.resolve() != (vc.ROOT / "vault").resolve()
    found = _knowledge(str(vc.ROOT / "knowledge" / "knowledge_index.md"), objective="PC-OPT-01", principal=ADM)   # F03: ammissione esplicita
    assert found["canonical"] is True
    relative = found["source"].removeprefix("vault:")
    assert (CANONICAL / relative).is_file()
    assert not (vc.ROOT / "vault" / relative).exists()
    assert "frozen 2026-07-19" not in found["source"]
    result = _mission_over(tmp_path, vc.ROOT / "knowledge" / "knowledge_index.md")
    assert result["outcome"] == "SUCCESS"
    assert result["model_calls"] == 0
    assert result["knowledge_sha256"] == found["sha256"]


def test_isolated_mission_reads_the_canonical_vault_synthetic(tmp_path, monkeypatch):
    """Equivalente su Vault SINTETICO del test di Cursor: stessa asserzione (la missione isolata legge il Vault del checkout principale
    senza percorso manuale, non la copia locale), nessun accesso al Vault operativo."""
    main, wt = _layout(tmp_path)
    (main / "vault" / "04-System" / "PC-OPT-01.md").write_text(
        "# PC-OPT-01 gestione delle risorse\nepistemic: CANDIDATE\nversion: 1\nPC-OPT-01: lease, scaricamento ordinato dei modelli.\n", encoding="utf-8")
    (wt / "vault" / "04-System").mkdir(parents=True)
    (wt / "vault" / "04-System" / "decoy.md").write_text("# decoy\nnessuna relazione\n", encoding="utf-8")
    monkeypatch.delenv("NEXUS_KNOWLEDGE_ROOT", raising=False)
    monkeypatch.setattr(vc, "ROOT", wt)
    resolved, rule = vc.vault_resolution()
    assert rule == "main_worktree_vault" and resolved.resolve() == (main / "vault").resolve()
    assert resolved.resolve() != (wt / "vault").resolve()
    found = _knowledge(str(wt / "knowledge" / "knowledge_index.md"), objective="PC-OPT-01", principal=ADM)
    assert found["canonical"] is True
    relative = found["source"].removeprefix("vault:")
    assert (main / "vault" / relative).is_file()
    assert not (wt / "vault" / relative).exists()
    assert "frozen 2026-07-19" not in found["source"]
    result = _mission_over(tmp_path, wt / "knowledge" / "knowledge_index.md")
    assert result["outcome"] == "SUCCESS"
    assert result["model_calls"] == 0
    assert result["knowledge_sha256"] == found["sha256"]


def test_main_checkout_itself_is_not_redirected(tmp_path, monkeypatch):
    main, wt = _layout(tmp_path)
    monkeypatch.delenv("NEXUS_KNOWLEDGE_ROOT", raising=False)
    monkeypatch.setattr(vc, "ROOT", main)
    assert vc.vault_resolution() == (main / "vault", "checkout_local_vault")
