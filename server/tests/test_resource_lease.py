"""The recovered lease reader stays fail-closed without the missing gateway wiring."""
from __future__ import annotations

from orchestrator_v1.core import resource_lease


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
