"""Ricomposizione - decisioni C (Resource Lease F-RL-27/28, politica legacy fail-closed) e D (coordinatore canonico esclusivo).
Isolato: percorsi in tmp_path, nessun lock reale, nessun processo protetto. La vitalita' e' simulata dove serve un caso ALIVE/DEAD/UNKNOWN
deterministico; l'esclusivita' del coordinatore e' provata con un SECONDO PROCESSO reale."""
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))
from orchestrator_v1.core import identity_lock as il  # noqa: E402
from orchestrator_v1.core import resource_lease as rl  # noqa: E402
from orchestrator_v1.core import task_queue as tq  # noqa: E402

TOKEN = "tok-holder-0123456789"
FRESH, OVER = 60, 13 * 3600
# (lock, vitalita', eta', chiamante, consentito, prefisso del motivo). Differenza dal Round R: il lock storico (senza token) NON da' titolarita'.
POLICY = [
    ("token", "DEAD", FRESH, "none", True, "LEASE_STALE_OWNER_GONE_NOT_A_CONFIRMED_STOP"),
    ("token", "DEAD", OVER, "none", True, "LEASE_STALE_OWNER_GONE_NOT_A_CONFIRMED_STOP"),
    ("legacy", "DEAD", FRESH, "none", True, "LEASE_STALE_OWNER_GONE_NOT_A_CONFIRMED_STOP"),
    ("token", "UNKNOWN", FRESH, "none", False, "LEASE_OWNER_UNVERIFIABLE_FAIL_CLOSED"),
    ("token", "UNKNOWN", FRESH, "holder_pid_only", False, "LEASE_OWNER_UNVERIFIABLE_FAIL_CLOSED"),
    ("token", "UNKNOWN", FRESH, "holder_wrong_token", False, "LEASE_OWNER_UNVERIFIABLE_FAIL_CLOSED"),
    ("token", "UNKNOWN", FRESH, "holder_token", True, "LEASE_HOLDER"),
    ("token", "UNKNOWN", OVER, "none", False, "LEASE_OWNER_UNVERIFIABLE_FAIL_CLOSED"),
    ("token", "ALIVE", FRESH, "none", False, "RESOURCE_LEASED_BY_HEAVY_MISSION"),
    ("token", "ALIVE", FRESH, "holder_pid_only", False, "RESOURCE_LEASED_BY_HEAVY_MISSION"),
    ("token", "ALIVE", FRESH, "holder_wrong_token", False, "RESOURCE_LEASED_BY_HEAVY_MISSION"),
    ("token", "ALIVE", FRESH, "holder_token", True, "LEASE_HOLDER"),
    ("token", "ALIVE", OVER, "none", False, "RESOURCE_LEASED_BY_HEAVY_MISSION"),
    ("token", "ALIVE", OVER, "holder_token", True, "LEASE_HOLDER"),
    ("token_noctime", "ALIVE", OVER, "none", False, "LEASE_OWNER_UNVERIFIABLE_FAIL_CLOSED"),
    ("token_noctime", "ALIVE", OVER, "holder_token", True, "LEASE_HOLDER"),
    ("token_noctime", "ALIVE", FRESH, "none", False, "RESOURCE_LEASED_BY_HEAVY_MISSION"),
    # --- LEGACY PID-only: NESSUNA autenticazione col solo PID (decisione C). Il PID in ambiente non basta, ne' con ALIVE ne' con UNKNOWN.
    ("legacy", "ALIVE", FRESH, "none", False, "LEASE_LEGACY_PID_ONLY_NOT_AUTHENTICATED"),
    ("legacy", "ALIVE", FRESH, "holder_pid_only", False, "LEASE_LEGACY_PID_ONLY_NOT_AUTHENTICATED"),
    ("legacy", "ALIVE", FRESH, "holder_wrong_token", False, "LEASE_LEGACY_PID_ONLY_NOT_AUTHENTICATED"),
    ("legacy", "ALIVE", OVER, "holder_pid_only", False, "LEASE_LEGACY_PID_ONLY_NOT_AUTHENTICATED"),
    ("legacy", "UNKNOWN", FRESH, "none", False, "LEASE_OWNER_UNVERIFIABLE_FAIL_CLOSED"),
    ("legacy", "UNKNOWN", FRESH, "holder_pid_only", False, "LEASE_LEGACY_PID_ONLY_NOT_AUTHENTICATED"),
]


def _write(tmp_path, kind, age, **extra):
    body = {"pid": os.getpid(), "owner": "heavy", "started": "x", "started_epoch": int(time.time()) - age}
    if kind in ("token", "token_noctime"):
        body["token_sha256"] = hashlib.sha256(TOKEN.encode()).hexdigest()
    if kind == "token":
        body["pid_ctime"] = rl._pid_ctime(os.getpid())
    body.update(extra)
    p = Path(tmp_path) / "heavy.lock"
    p.write_text(json.dumps(body), encoding="utf-8")
    return p


def _clean_env(monkeypatch):
    for k in ("NEXUS_HEAVY_LEASE_PID", "NEXUS_HEAVY_LEASE_TOKEN", "NEXUS_RESOURCE_LEASE_DISABLED"):
        monkeypatch.delenv(k, raising=False)


@pytest.mark.parametrize("kind,liveness,age,caller,allowed,reason", POLICY, ids=["%s-%s-%s-%s" % (r[0], r[1], r[2], r[3]) for r in POLICY])
def test_c_policy_table(tmp_path, monkeypatch, kind, liveness, age, caller, allowed, reason):
    _clean_env(monkeypatch)
    monkeypatch.setattr(il, "owner_state", lambda held: (liveness, None if liveness != "UNKNOWN" else "OWNER_LIVENESS_UNKNOWN"))
    p = _write(tmp_path, kind, age)
    if caller != "none":
        monkeypatch.setenv("NEXUS_HEAVY_LEASE_PID", str(os.getpid()))
    if caller == "holder_token":
        monkeypatch.setenv("NEXUS_HEAVY_LEASE_TOKEN", TOKEN)
    elif caller == "holder_wrong_token":
        monkeypatch.setenv("NEXUS_HEAVY_LEASE_TOKEN", "sbagliato")
    ok, why = rl.model_load_allowed(p)
    assert ok is allowed and why.startswith(reason), (ok, why)


def test_c_the_policy_never_lets_a_legacy_lock_through_by_pid_alone():
    assert not any(r[0] == "legacy" and r[4] and r[3] != "none" for r in POLICY)


def test_c_spoofed_pid_in_the_environment_does_not_authenticate(tmp_path, monkeypatch):
    """PID spoofato: un processo qualunque imposta NEXUS_HEAVY_LEASE_PID uguale al PID del lock. Con lock a token non basta."""
    _clean_env(monkeypatch)
    monkeypatch.setattr(il, "owner_state", lambda held: ("ALIVE", None))
    p = _write(tmp_path, "token", FRESH)
    monkeypatch.setenv("NEXUS_HEAVY_LEASE_PID", str(os.getpid()))
    assert rl.model_load_allowed(p)[0] is False


def test_c_reused_pid_is_dead_and_does_not_block(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setattr(il, "owner_state", lambda held: ("DEAD", "PID_REUSED_CREATION_TIME_MISMATCH"))
    p = _write(tmp_path, "token", FRESH)
    ok, why = rl.model_load_allowed(p)
    assert ok is True and why.startswith("LEASE_STALE")


@pytest.mark.parametrize("content", [
    "[]", "null", "42", '"x"', "{}", '{"pid": "12"}', '{"pid": true}', '{"pid": 0}', '{"pid": -5}', '{"pid": 1.5}', "{non json", "",
], ids=lambda c: repr(c)[:20])
def test_c_malformed_record_is_unreadable_and_denies(tmp_path, monkeypatch, content):
    _clean_env(monkeypatch)
    p = Path(tmp_path) / "heavy.lock"
    p.write_text(content, encoding="utf-8")
    assert rl.lease_state(p)["state"] == "UNREADABLE"
    ok, why = rl.model_load_allowed(p)
    assert ok is False and why == "LEASE_UNREADABLE_FAIL_CLOSED"
    assert rl.legacy_inventory(p)["action"] == "OPERATOR_REVIEW"


def test_c_operator_switch_is_still_the_only_override(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setattr(il, "owner_state", lambda held: ("UNKNOWN", "OWNER_LIVENESS_UNKNOWN"))
    p = _write(tmp_path, "legacy", FRESH)
    assert rl.model_load_allowed(p)[0] is False
    monkeypatch.setenv("NEXUS_RESOURCE_LEASE_DISABLED", "1")
    assert rl.model_load_allowed(p) == (True, "LEASE_DISABLED_BY_OPERATOR")


@pytest.mark.parametrize("liveness,cls,action", [
    ("ALIVE", "LEGACY_OWNER_ALIVE", "WAIT_FOR_HOLDER_EXIT_NOT_REMOVED"),
    ("UNKNOWN", "LEGACY_OWNER_UNKNOWN", "OPERATOR_REVIEW_NOT_REMOVED"),
    ("DEAD", "LEGACY_OWNER_DEAD", "RECOVERABLE_BY_CANONICAL_COORDINATOR"),
])
def test_c_inventory_classifies_legacy_locks_read_only(tmp_path, monkeypatch, liveness, cls, action):
    monkeypatch.setattr(il, "owner_state", lambda held: (liveness, None))
    p = _write(tmp_path, "legacy", FRESH)
    before = p.read_bytes()
    inv = rl.legacy_inventory(p)
    assert inv["classification"] == cls and inv["action"] == action and inv["legacy"] is True
    assert p.read_bytes() == before                      # sola lettura


def test_c_inventory_of_current_format_and_absent_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(il, "owner_state", lambda held: ("ALIVE", None))
    assert rl.legacy_inventory(Path(tmp_path) / "nessuno.lock")["action"] == "NONE"
    assert rl.legacy_inventory(_write(tmp_path, "token", FRESH))["classification"] == "CURRENT_FORMAT_TOKEN"


@pytest.mark.parametrize("liveness", ["ALIVE", "UNKNOWN"])
def test_c_migration_never_removes_alive_or_unknown_even_with_the_coordinator(tmp_path, monkeypatch, liveness):
    monkeypatch.setattr(il, "owner_state", lambda held: (liveness, None))
    p = _write(tmp_path, "legacy", FRESH)
    res = rl.migrate_legacy(p, coordinator_held=True)
    assert res["migrated"] is False and p.exists()


def test_c_migration_of_a_confirmed_dead_legacy_lock_needs_the_coordinator(tmp_path, monkeypatch):
    monkeypatch.setattr(il, "owner_state", lambda held: ("DEAD", None))
    p = _write(tmp_path, "legacy", FRESH)
    assert rl.migrate_legacy(p, coordinator_held=False) ["reason"] == "COORDINATOR_NOT_HELD" and p.exists()
    assert rl.migrate_legacy(p, coordinator_held=True)["migrated"] is True and not p.exists()


def test_c_migration_does_not_touch_a_lock_that_changed_after_the_inventory(tmp_path, monkeypatch):
    monkeypatch.setattr(il, "owner_state", lambda held: ("DEAD", None))
    p = _write(tmp_path, "legacy", FRESH)
    real = rl.legacy_inventory
    calls = {"n": 0}

    def swapped(path=None):
        out = real(path)
        calls["n"] += 1
        if calls["n"] == 1:                                # dopo l'inventario un altro possessore pubblica un lock a token
            Path(path).write_text(json.dumps({"pid": os.getpid(), "token_sha256": "ab" * 32, "started_epoch": int(time.time())}), encoding="utf-8")
        return out
    monkeypatch.setattr(rl, "legacy_inventory", swapped)
    res = rl.migrate_legacy(p, coordinator_held=True)
    assert res["migrated"] is False and res["reason"] == "LOCK_CHANGED_DURING_MIGRATION" and p.exists()


def test_c_denial_prefixes_cover_every_denial_reason_a_consumer_can_see(tmp_path, monkeypatch):
    _clean_env(monkeypatch)
    seen = set()
    for kind, liveness, age, caller, allowed, _ in POLICY:
        if allowed:
            continue
        monkeypatch.setattr(il, "owner_state", lambda held, l=liveness: (l, None))
        p = _write(tmp_path, kind, age)
        ok, why = rl.model_load_allowed(p)
        assert rl.is_denial(why), why
        seen.add(why.split("_PID_")[0])
    assert rl.is_denial("LEASE_UNREADABLE_FAIL_CLOSED") and not rl.is_denial("LEASE_FREE") and not rl.is_denial("LEASE_HOLDER")


def test_c_gateway_treats_every_lease_denial_as_a_deferral():
    src = (SERVER.parent / "LocalBridge" / "nexus_local_inference_gateway.py").read_text(encoding="utf-8", errors="replace")
    for prefix in rl.DENIAL_PREFIXES:
        assert prefix.rstrip("_") in src or prefix in src, prefix


# ---------------------------------------------------------------------- F-RL-28: scadenza esatta del claim
def _queue_with_claim(tmp_path, expires):
    q = tq.TaskQueue(str(Path(tmp_path) / "q.json"))
    claim = {"token": "tok1", "owner": "d1"}
    if expires is not ...:
        claim["lease_expires_at"] = expires
    q._save({"T1": {"task_id": "T1", "state": "QUEUED", "dispatch_claim": claim}})
    return q


def _iso(delta):
    return (datetime.now(timezone.utc) + timedelta(seconds=delta)).isoformat()


def test_c_frl28_a_valid_claim_passes(tmp_path):
    assert _queue_with_claim(tmp_path, _iso(300)).assert_claim("T1", "tok1")["task_id"] == "T1"


@pytest.mark.parametrize("expires", [_iso(-1), _iso(-3600), ..., None, "", "non-una-data", 12345], ids=["scaduto1s", "scaduto1h", "assente", "none", "vuoto", "garbage", "int"])
def test_c_frl28_an_expired_missing_or_unreadable_expiry_is_refused(tmp_path, expires):
    with pytest.raises(AssertionError, match="invalid or expired dispatch claim"):
        _queue_with_claim(tmp_path, expires).assert_claim("T1", "tok1")


def test_c_frl28_wrong_token_is_still_refused_and_no_token_means_no_expiry_check(tmp_path):
    q = _queue_with_claim(tmp_path, _iso(-10))
    with pytest.raises(AssertionError):
        q.assert_claim("T1", "altro")
    q2 = tq.TaskQueue(str(Path(tmp_path) / "q2.json"))
    q2._save({"T2": {"task_id": "T2", "state": "QUEUED", "dispatch_claim": None}})
    assert q2.assert_claim("T2", None)["task_id"] == "T2"          # nessun token presentato e nessun claim: invariato


# ---------------------------------------------------------------------- D: coordinatore canonico
CHILD = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
from orchestrator_v1.core import task_queue as tq
q = tq.TaskQueue(sys.argv[2])
c = tq.coordinator_for(q.path)
print("ACQUIRED" if c.acquire() else "REFUSED:" + str(c.reason), flush=True)
sys.stdin.readline()
"""


def _running_queue(path):
    q = tq.TaskQueue(str(path))
    q._save({"T1": {"task_id": "T1", "state": "RUNNING", "dispatch_claim": None}})
    return q


def _fresh_coordinator(q):
    """Una nuova istanza per percorso (isolamento tra test): il registro e' per processo."""
    tq._COORDINATORS.pop(os.path.abspath(str(q.path)), None)


def test_d_the_coordinator_recovers_and_records_why(tmp_path):
    q = _running_queue(Path(tmp_path) / "q.json")
    _fresh_coordinator(q)
    try:
        assert q.recover_orphaned_running("o1") == ["T1"]
        assert q.last_recovery == {"enabled": True, "reason": None, "recovered": 1}
        assert q.get("T1")["recovery"]["classification"] == "ORPHANED_RUNNING_AFTER_RESTART"
    finally:
        tq.coordinator_for(q.path).release()


def test_d_a_second_process_holding_the_coordinator_disables_recovery_and_changes_nothing(tmp_path):
    path = Path(tmp_path) / "q.json"
    q = _running_queue(path)
    _fresh_coordinator(q)
    child = subprocess.Popen([sys.executable, "-I", "-c", CHILD, str(SERVER), str(path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == "ACQUIRED"
        before = path.read_bytes()
        assert q.recover_orphaned_running("o1") == []
        assert q.last_recovery["enabled"] is False and q.last_recovery["reason"] == "COORDINATOR_HELD_BY_OTHER_OR_UNVERIFIABLE"
        assert path.read_bytes() == before and q.get("T1")["state"] == "RUNNING"       # il task NON e' stato toccato
    finally:
        child.stdin.write("\n"); child.stdin.flush(); child.wait(timeout=20)
        tq.coordinator_for(q.path).release()


def test_d_after_the_holder_dies_the_dead_coordinator_is_recoverable_and_recovery_resumes(tmp_path):
    path = Path(tmp_path) / "q.json"
    q = _running_queue(path)
    _fresh_coordinator(q)
    child = subprocess.Popen([sys.executable, "-I", "-c", CHILD, str(SERVER), str(path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == "ACQUIRED"
        assert q.recover_orphaned_running("o1") == []
        child.kill(); child.wait(timeout=20)               # morte senza rilascio: il lockfile resta, con identita' di un processo DEAD
        assert Path(str(path) + ".coordinator").exists()
        assert q.recover_orphaned_running("o1") == ["T1"]
        assert q.last_recovery["enabled"] is True
    finally:
        if child.poll() is None:
            child.kill()
        tq.coordinator_for(q.path).release()


def test_d_unverifiable_coordinator_liveness_never_enables_recovery(tmp_path, monkeypatch):
    path = Path(tmp_path) / "q.json"
    q = _running_queue(path)
    _fresh_coordinator(q)
    child = subprocess.Popen([sys.executable, "-I", "-c", CHILD, str(SERVER), str(path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().strip() == "ACQUIRED"
        monkeypatch.setattr(il, "process_state", lambda pid: il.UNKNOWN)
        assert q.recover_orphaned_running("o1") == [] and q.last_recovery["enabled"] is False
        assert q.get("T1")["state"] == "RUNNING"
    finally:
        child.stdin.write("\n"); child.stdin.flush(); child.wait(timeout=20)
        tq.coordinator_for(q.path).release()


def test_d_an_unavailable_lock_path_disables_recovery(tmp_path, monkeypatch):
    q = _running_queue(Path(tmp_path) / "q.json")
    _fresh_coordinator(q)
    monkeypatch.setattr(il, "publish", lambda *a, **k: (_ for _ in ()).throw(OSError("no links")))
    assert q.recover_orphaned_running("o1") == []
    assert q.last_recovery["enabled"] is False and q.last_recovery["reason"].startswith("COORDINATOR_LOCK_UNAVAILABLE")
    assert q.get("T1")["state"] == "RUNNING"


def test_d_the_in_process_rlock_alone_is_not_the_multiwriter_guarantee_it_is_documented():
    doc = tq._Coordinator.__doc__
    assert "NON la sicurezza di piu' scrittori" in doc or "non la sicurezza di piu' scrittori" in doc.lower()
