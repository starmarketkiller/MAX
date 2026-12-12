"""F07 (VEGETA 24fbb850e7): identita' stabile del titolare, scadenza non alterabile, acquisizione atomica con contenuto
completo, controllo risorse sotto lease (rimisura dopo l'acquisizione, --check coerente col lease). Nessun secondo Resource
Governor: stesse due componenti (tools/nexus_heavy_run.py e orchestrator_v1/core/resource_lease.py), solo piu' rigorose.
Il lease e' un meccanismo di cooperazione tra componenti dello stesso utente, non un confine di sicurezza."""
import hashlib
import importlib.util
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from orchestrator_v1.core import resource_lease as rl  # noqa: E402

SPEC = importlib.util.spec_from_file_location("nexus_heavy_run", Path(__file__).resolve().parents[2] / "tools" / "nexus_heavy_run.py")
hr = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(hr)

GOOD = {"available_mib": 8000, "commit_percent": 40.0}


def _v2(tmp_path, *, pid=None, ctime="auto", token="tok-123", started_epoch=None, name="heavy.lock"):
    pid = os.getpid() if pid is None else pid
    held = {"pid": pid, "owner": "test", "started": "2026-12-10T00:00:00", "version": 2,
            "pid_ctime": rl._pid_ctime(pid) if ctime == "auto" else ctime,
            "token_sha256": hashlib.sha256(token.encode()).hexdigest() if token else None,
            "started_epoch": int(time.time()) if started_epoch is None else started_epoch}
    p = tmp_path / name
    p.write_text(json.dumps(held), encoding="utf-8")
    return p


# ---- identita' stabile
def test_process_creation_time_is_readable_and_stable_for_this_process():
    a, b = rl._pid_ctime(os.getpid()), rl._pid_ctime(os.getpid())
    assert a is not None and a == b and hr._pid_ctime(os.getpid()) == a


def test_reused_pid_with_different_creation_time_is_not_the_holder(tmp_path):
    p = _v2(tmp_path, ctime=12345)                      # stesso PID vivo, ma e' un altro processo
    st = rl.lease_state(p)
    assert st["state"] == "STALE" and st.get("reason") == "PID_REUSED_CREATION_TIME_MISMATCH"


def test_matching_creation_time_keeps_the_lease_active(tmp_path):
    assert rl.lease_state(_v2(tmp_path))["state"] == "ACTIVE"


def test_acquire_reports_pid_reuse_as_stale_not_busy(tmp_path, monkeypatch):
    monkeypatch.setattr(hr, "LOCK_PATH", _v2(tmp_path, ctime=999))
    ok, why = hr.acquire("x")
    assert ok is False and why.startswith("STALE_LOCK_OWNER_GONE") and "PID_REUSED" in why


def test_holder_must_present_the_lease_token_not_just_the_pid(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_HEAVY_LOCK", str(_v2(tmp_path, token="segreto")))
    monkeypatch.setenv(rl.HOLDER_ENV, str(os.getpid()))
    monkeypatch.delenv(rl.TOKEN_ENV, raising=False)
    ok, why = rl.model_load_allowed()
    assert not ok and why.startswith("RESOURCE_LEASED")                   # solo il PID (falsificabile) non basta
    monkeypatch.setenv(rl.TOKEN_ENV, "sbagliato")
    assert not rl.model_load_allowed()[0]
    monkeypatch.setenv(rl.TOKEN_ENV, "segreto")
    assert rl.model_load_allowed() == (True, "LEASE_HOLDER")


def test_token_is_stored_hashed_never_in_clear(tmp_path, monkeypatch):
    monkeypatch.setattr(hr, "LOCK_PATH", tmp_path / "heavy.lock")
    assert hr.acquire("a")[0]
    raw = (tmp_path / "heavy.lock").read_text(encoding="utf-8")
    held = json.loads(raw)
    assert hr.LEASE_TOKEN and hr.LEASE_TOKEN not in raw and held["token_sha256"] == hashlib.sha256(hr.LEASE_TOKEN.encode()).hexdigest()
    hr.release()


def test_wrong_pid_in_env_never_makes_a_holder_even_with_the_right_token(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_HEAVY_LOCK", str(_v2(tmp_path, token="t")))
    monkeypatch.setenv(rl.HOLDER_ENV, str(os.getpid() + 1))
    monkeypatch.setenv(rl.TOKEN_ENV, "t")
    assert not rl.model_load_allowed()[0]


def test_legacy_lock_without_token_or_creation_time_still_works(tmp_path, monkeypatch):
    p = tmp_path / "heavy.lock"
    p.write_text(json.dumps({"pid": os.getpid(), "owner": "old", "started": "2026-12-09T00:00:00"}), encoding="utf-8")
    monkeypatch.setenv("NEXUS_HEAVY_LOCK", str(p))
    monkeypatch.delenv(rl.HOLDER_ENV, raising=False)
    assert rl.lease_state(p)["state"] == "ACTIVE" and not rl.model_load_allowed()[0]
    # Ricomposizione 01 (decisione C): il lock storico (senza token) NON autentica nessuno col solo PID, nemmeno il PID coincidente nell'ambiente.
    monkeypatch.setenv(rl.HOLDER_ENV, str(os.getpid()))
    ok, why = rl.model_load_allowed()
    assert ok is False and why.startswith("LEASE_LEGACY_PID_ONLY_NOT_AUTHENTICATED")


# ---- scadenza non alterabile
def test_expiry_uses_the_recorded_start_not_the_file_mtime(tmp_path):
    old = _v2(tmp_path, started_epoch=int(time.time()) - rl.MAX_LEASE_AGE_SECONDS - 60)
    os.utime(old, None)                                   # mtime "fresco": non deve rinnovare il lease
    st = rl.lease_state(old)
    assert st["age_seconds"] > rl.MAX_LEASE_AGE_SECONDS   # l'eta' viene dall'avvio REGISTRATO, non dall'mtime
    # Ricomposizione 01 (F-RL-27): un titolare VIVO con identita' confermata resta ACTIVE anche oltre 12 h (over_age); non e' piu' STALE per sola eta'.
    assert st["state"] == "ACTIVE" and st.get("over_age") is True


def test_expiry_by_age_alone_never_frees_an_alive_owner_but_a_confirmed_dead_one_is_stale(tmp_path, monkeypatch):
    from orchestrator_v1.core import identity_lock as il
    old = _v2(tmp_path, started_epoch=int(time.time()) - rl.MAX_LEASE_AGE_SECONDS - 60)
    assert rl.lease_state(old)["state"] == "ACTIVE"
    monkeypatch.setattr(il, "owner_state", lambda held: ("DEAD", None))
    assert rl.lease_state(old)["state"] == "STALE"


def test_recent_start_with_old_mtime_stays_active(tmp_path):
    p = _v2(tmp_path, started_epoch=int(time.time()) - 5)
    past = time.time() - rl.MAX_LEASE_AGE_SECONDS - 600
    os.utime(p, (past, past))
    assert rl.lease_state(p)["state"] == "ACTIVE"


def test_expiry_is_judged_with_the_injected_clock(tmp_path):
    p = _v2(tmp_path, started_epoch=1_000_000)
    at = rl.lease_state(p, now=1_000_000 + rl.MAX_LEASE_AGE_SECONDS)
    after = rl.lease_state(p, now=1_000_000 + rl.MAX_LEASE_AGE_SECONDS + 1)
    assert at["state"] == "ACTIVE" and "over_age" not in at
    assert after["state"] == "ACTIVE" and after.get("over_age") is True            # F-RL-27: oltre il limite il titolare vivo e' segnalato, non liberato
    assert after["age_seconds"] == at["age_seconds"] + 1                           # l'orologio iniettato governa l'eta'


# ---- acquisizione atomica con contenuto completo
def test_lock_content_is_complete_the_moment_the_lock_exists(tmp_path, monkeypatch):
    lock = tmp_path / "heavy.lock"
    monkeypatch.setattr(hr, "LOCK_PATH", lock)
    seen, stop = [], threading.Event()

    def reader():
        while not stop.is_set():
            try:
                raw = lock.read_bytes()
            except OSError:
                continue
            seen.append(raw)
    t = threading.Thread(target=reader)
    t.start()
    try:
        for _ in range(40):
            assert hr.acquire("a")[0]
            hr.release()
    finally:
        stop.set(); t.join()
    assert seen, "nessuna lettura concorrente effettuata"
    for raw in seen:
        held = json.loads(raw)                            # mai vuoto, mai parziale
        assert {"pid", "pid_ctime", "token_sha256", "started_epoch", "version"} <= set(held)


def test_only_one_thread_acquires_and_no_temp_file_is_left(tmp_path, monkeypatch):
    monkeypatch.setattr(hr, "LOCK_PATH", tmp_path / "heavy.lock")
    out, barrier = [], threading.Barrier(10)

    def go():
        barrier.wait()
        out.append(hr.acquire("t")[0])
    ts = [threading.Thread(target=go) for _ in range(10)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert out.count(True) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["heavy.lock"]
    hr.release()


def test_release_requires_the_same_process_identity_and_token(tmp_path, monkeypatch):
    lock = tmp_path / "heavy.lock"
    monkeypatch.setattr(hr, "LOCK_PATH", lock)
    assert hr.acquire("a")[0]
    held = json.loads(lock.read_text(encoding="utf-8"))
    held["token_sha256"] = hashlib.sha256(b"altro").hexdigest()        # lock di un altro titolare con lo stesso PID
    lock.write_text(json.dumps(held), encoding="utf-8")
    hr.release()
    assert lock.exists()
    lock.unlink()


# ---- controllo risorse sotto lease
def test_check_mode_does_not_admit_while_a_live_lease_exists(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(hr, "LOCK_PATH", _v2(tmp_path))
    monkeypatch.setattr(hr, "measure", lambda: GOOD)
    assert hr.main(["--check"]) == 75
    assert "BUSY" in capsys.readouterr().out


def test_check_mode_admits_when_free_and_does_not_take_the_lease(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(hr, "LOCK_PATH", tmp_path / "heavy.lock")
    monkeypatch.setattr(hr, "measure", lambda: GOOD)
    assert hr.main(["--check"]) == 0
    assert not (tmp_path / "heavy.lock").exists() and '"admitted": true' in capsys.readouterr().out


def test_memory_is_measured_again_after_acquiring_and_the_lease_is_returned(tmp_path, monkeypatch, capsys):
    lock = tmp_path / "heavy.lock"
    monkeypatch.setattr(hr, "LOCK_PATH", lock)
    snaps = iter([GOOD, {"available_mib": 100, "commit_percent": 40.0}])
    monkeypatch.setattr(hr, "measure", lambda: next(snaps))
    ran = []
    monkeypatch.setattr(hr.subprocess, "run", lambda *a, **k: ran.append(a) or type("R", (), {"returncode": 0})())
    assert hr.main(["--", sys.executable, "-c", "print(1)"]) == 75
    assert ran == [] and not lock.exists() and "RECHECK_AFTER_ACQUIRE" in capsys.readouterr().out


def test_child_receives_pid_and_token_matching_the_lock(tmp_path, monkeypatch):
    lock = tmp_path / "heavy.lock"
    monkeypatch.setattr(hr, "LOCK_PATH", lock)
    monkeypatch.setattr(hr, "measure", lambda: GOOD)
    seen = {}

    def fake_run(cmd, env=None, **k):
        seen["env"] = env
        seen["held"] = json.loads(lock.read_text(encoding="utf-8"))
        return type("R", (), {"returncode": 0})()
    monkeypatch.setattr(hr.subprocess, "run", fake_run)
    assert hr.main(["--", "x"]) == 0
    assert seen["env"]["NEXUS_HEAVY_LEASE_PID"] == str(os.getpid())
    assert hashlib.sha256(seen["env"]["NEXUS_HEAVY_LEASE_TOKEN"].encode()).hexdigest() == seen["held"]["token_sha256"]
    assert not lock.exists()


def test_missing_command_is_a_usage_error_and_takes_no_lease(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(hr, "LOCK_PATH", tmp_path / "heavy.lock")
    monkeypatch.setattr(hr, "measure", lambda: GOOD)
    assert hr.main([]) == 2
    assert not (tmp_path / "heavy.lock").exists()
