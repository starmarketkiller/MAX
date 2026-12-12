"""Lease di risorse: nessun caricamento di modello mentre una missione pesante e' attiva; il titolare puo' usarlo."""
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from orchestrator_v1.core import ollama_worker, resource_lease  # noqa: E402


def _lock(tmp_path, pid):
    p = tmp_path / "heavy.lock"
    p.write_text(json.dumps({"pid": pid, "owner": "test", "started": "2026-12-09T00:00:00"}), encoding="utf-8")
    return p


def test_free_when_no_lock(tmp_path):
    assert resource_lease.lease_state(tmp_path / "none.lock")["state"] == "FREE"


def _token_lock(tmp_path, pid, token="tok-test-holder"):
    """Lock nel formato corrente: nel file c'e' solo lo SHA-256 del token; il titolare presenta il token (decisione C)."""
    p = tmp_path / "heavy.lock"
    p.write_text(json.dumps({"pid": pid, "owner": "test", "started": "2026-12-09T00:00:00",
                             "token_sha256": hashlib.sha256(token.encode()).hexdigest()}), encoding="utf-8")
    return p


def test_active_lease_blocks_other_components(tmp_path, monkeypatch):
    # Originale: lock storico (senza token). Ricomposizione (decisione C): resta un DINIEGO, con il motivo del lock storico non autenticato.
    monkeypatch.setenv("NEXUS_HEAVY_LOCK", str(_lock(tmp_path, os.getpid())))
    monkeypatch.delenv(resource_lease.HOLDER_ENV, raising=False)
    ok, why = resource_lease.model_load_allowed()
    assert not ok and why.startswith("LEASE_LEGACY_PID_ONLY_NOT_AUTHENTICATED") and resource_lease.is_denial(why)


def test_active_token_lease_blocks_other_components_with_the_original_reason(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_HEAVY_LOCK", str(_token_lock(tmp_path, os.getpid())))
    monkeypatch.delenv(resource_lease.HOLDER_ENV, raising=False)
    monkeypatch.delenv(resource_lease.TOKEN_ENV, raising=False)
    ok, why = resource_lease.model_load_allowed()
    assert not ok and why.startswith("RESOURCE_LEASED_BY_HEAVY_MISSION")


def test_holder_and_descendants_are_allowed(tmp_path, monkeypatch):
    # Il titolare (e i discendenti, che ereditano PID e TOKEN) passano presentando il TOKEN del lock: il solo PID non basta piu' (decisione C).
    monkeypatch.setenv("NEXUS_HEAVY_LOCK", str(_token_lock(tmp_path, os.getpid())))
    monkeypatch.setenv(resource_lease.HOLDER_ENV, str(os.getpid()))
    monkeypatch.setenv(resource_lease.TOKEN_ENV, "tok-test-holder")
    assert resource_lease.model_load_allowed() == (True, "LEASE_HOLDER")


def test_legacy_pid_only_lock_does_not_authenticate_even_the_matching_pid(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_HEAVY_LOCK", str(_lock(tmp_path, os.getpid())))
    monkeypatch.setenv(resource_lease.HOLDER_ENV, str(os.getpid()))
    monkeypatch.delenv(resource_lease.TOKEN_ENV, raising=False)
    ok, why = resource_lease.model_load_allowed()
    assert not ok and why.startswith("LEASE_LEGACY_PID_ONLY_NOT_AUTHENTICATED")


def test_stale_lease_does_not_block_but_is_not_a_confirmed_stop(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_HEAVY_LOCK", str(_lock(tmp_path, 2 ** 22 + 12345)))
    ok, why = resource_lease.model_load_allowed()
    assert ok and "NOT_A_CONFIRMED_STOP" in why


def test_unreadable_lease_fails_closed(tmp_path, monkeypatch):
    p = tmp_path / "heavy.lock"
    p.write_text("{not json", encoding="utf-8")
    monkeypatch.setenv("NEXUS_HEAVY_LOCK", str(p))
    ok, why = resource_lease.model_load_allowed()
    assert not ok and "FAIL_CLOSED" in why


def test_worker_makes_no_network_call_while_leased(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_HEAVY_LOCK", str(_lock(tmp_path, os.getpid())))
    monkeypatch.delenv(resource_lease.HOLDER_ENV, raising=False)
    calls = []
    monkeypatch.setattr(ollama_worker.requests, "get", lambda *a, **k: calls.append(("get", a)))
    monkeypatch.setattr(ollama_worker.requests, "post", lambda *a, **k: calls.append(("post", a)))
    out = ollama_worker.call_local_model("ciao")
    assert out["success"] is False and resource_lease.is_denial(out["error"])     # decisione C: ogni diniego del lease, nessuna chiamata di rete
    assert calls == []


def test_generate_payload_has_finite_keep_alive(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_HEAVY_LOCK", str(tmp_path / "free.lock"))
    seen = {}

    class R:
        status_code = 200

        def json(self):
            return {"response": "x", "eval_count": 1, "eval_duration": 1}

    monkeypatch.setattr(ollama_worker, "list_installed_models", lambda timeout=5: (["ministral-3:3b"], None))
    monkeypatch.setattr(ollama_worker, "_unload_other_models", lambda m: None)

    def post(url, json=None, timeout=None):
        seen["payload"] = json
        return R()

    monkeypatch.setattr(ollama_worker.requests, "post", post)
    ollama_worker.call_local_model("ciao", ensure_single_resident=False)
    assert seen["payload"]["keep_alive"] not in (None, -1, "-1", 0)


# --- Test di Cursor (AO08 d7dc00a2), conservati senza modifiche: stesso modulo, stessi contratti (FREE, illeggibile = fail-closed, interruttore operatore) ---
def test_missing_lock_is_free(tmp_path):
    assert resource_lease.lease_state(tmp_path / "absent.lock")["state"] == "FREE"
    assert resource_lease.model_load_allowed(tmp_path / "absent.lock") == (True, "LEASE_FREE")


def test_unreadable_lock_refuses_a_model_load(tmp_path):
    path = tmp_path / "lock"
    path.write_text("{", encoding="utf-8")
    assert resource_lease.model_load_allowed(path) == (False, "LEASE_UNREADABLE_FAIL_CLOSED")


def test_operator_switch_is_explicit(monkeypatch, tmp_path):
    monkeypatch.setenv("NEXUS_RESOURCE_LEASE_DISABLED", "1")
    assert resource_lease.model_load_allowed(tmp_path / "absent.lock")[1] == "LEASE_DISABLED_BY_OPERATOR"
