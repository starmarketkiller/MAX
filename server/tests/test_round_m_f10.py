"""Round M F10 - il lock della telemetria Trading e' legato all'IDENTITA' del possessore (pid + creazione del processo + token):
un possessore vivo non viene mai rimosso per anzianita'; un lock orfano o con PID riusato si recupera; il rilascio cancella solo
il proprio lock; piu' recuperatori in corsa non rompono l'esclusione. Riusa il meccanismo di lease esistente."""
import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from orchestrator_v1.core import resource_lease as rl  # noqa: E402
from trading_v1 import supervisor as sv  # noqa: E402
from trading_v1.supervisor import TradingSupervisor  # noqa: E402

SERVER = Path(__file__).resolve().parents[1]


def _ev(i):
    return {"kind": "POSITION", "client_id": "ticket:%d" % i, "ticket": i, "position_id": i, "strategy_id": "S"}


def _lock(path):
    return path.with_name(path.name + ".lock")


def _write_lock(path, pid, ctime, token="T-EXTERNAL", age=0.0):
    lk = _lock(path)
    lk.write_text(json.dumps({"pid": pid, "pid_ctime": ctime, "token": token, "created_at": time.time()}), encoding="utf-8")
    if age:
        old = time.time() - age
        os.utime(lk, (old, old))
    return lk


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-I", "-c", "pass"])
    p.wait()
    return p.pid


@pytest.fixture
def book(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    b = TradingSupervisor(path)
    monkeypatch.setattr(sv, "LOCK_TIMEOUT_S", 0.4)
    return b, path


# ---------------- acquisizione: il lock porta l'identita' del possessore
def test_lock_file_carries_the_identity_of_the_holder(book):
    b, path = book
    with b._exclusive():
        held = sv._holder(_lock(path))
    assert held["pid"] == os.getpid() and held["pid_ctime"] == rl._pid_ctime(os.getpid()) and len(held["token"]) == 32
    assert not _lock(path).exists()


# ---------------- possessore vivo: mai rimosso, nemmeno se vecchio
def test_lock_of_this_process_that_it_is_currently_holding_is_not_removed(book):
    b, path = book
    lk = _write_lock(path, os.getpid(), rl._pid_ctime(os.getpid()), age=3600)
    sv._HELD.add(str(lk))                                   # questo processo sta dentro la sezione critica
    try:
        assert sv._recover_if_orphan(lk) is False and lk.exists()
    finally:
        sv._HELD.discard(str(lk))


def test_own_leftover_after_a_failed_release_is_recovered(book):
    b, path = book
    lk = _write_lock(path, os.getpid(), rl._pid_ctime(os.getpid()), token="T-RESIDUO")    # non e' in _HELD: lo teneva una sezione gia' conclusa
    assert b.ingest(_ev(1))["state"] == "CONFIRMED" and not lk.exists()


def test_live_foreign_process_holder_is_not_removed(book):
    b, path = book
    other = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(30)"])
    try:
        time.sleep(0.3)
        lk = _write_lock(path, other.pid, rl._pid_ctime(other.pid), age=3600)
        with pytest.raises(TimeoutError):
            b.ingest(_ev(1))
        assert lk.exists()
    finally:
        other.kill(); other.wait()


# ---------------- orfano e PID riusato: recuperati
def test_orphan_lock_of_a_dead_process_is_recovered_immediately_even_if_fresh(book):
    b, path = book
    _write_lock(path, _dead_pid(), None, age=0.0)
    t0 = time.monotonic()
    assert b.ingest(_ev(1))["state"] == "CONFIRMED"
    assert time.monotonic() - t0 < 0.3 and not _lock(path).exists()


def test_reused_pid_with_different_creation_time_is_recovered(book):
    b, path = book
    real = rl._pid_ctime(os.getpid())
    _write_lock(path, os.getpid(), real - 12345, age=0.0)        # stesso PID, un'altra creazione del processo
    assert b.ingest(_ev(1))["state"] == "CONFIRMED"


# ---------------- formato storico / illeggibile: solo per anzianita'
def test_unreadable_fresh_lock_is_respected_and_old_one_is_recovered(book):
    b, path = book
    lk = _lock(path); lk.write_text("x")
    with pytest.raises(TimeoutError):
        b.ingest(_ev(1))
    assert lk.exists()
    old = time.time() - 120
    os.utime(lk, (old, old))
    assert b.ingest(_ev(1))["state"] == "CONFIRMED"


def test_identity_without_valid_pid_or_token_counts_as_unreadable(book):
    b, path = book
    for body in ('{"pid": "7", "token": "t"}', '{"pid": 0, "token": "t"}', '{"pid": true, "token": "t"}', '{"pid": 5}', "[]"):
        lk = _lock(path); lk.write_text(body)
        assert sv._holder(lk) is None
        lk.unlink()


# ---------------- rilascio legato al token
def test_release_removes_only_the_own_lock(book):
    b, path = book
    with b._exclusive():
        lk = _lock(path)
        lk.write_text(json.dumps({"pid": os.getpid(), "pid_ctime": None, "token": "T-ALTRUI"}))   # il lock non e' piu' nostro
    assert lk.exists() and json.loads(lk.read_text())["token"] == "T-ALTRUI"


def test_release_after_normal_use_leaves_no_lock_and_no_reaper_file(book):
    b, path = book
    b.ingest(_ev(1))
    assert not _lock(path).exists() and not path.with_name(path.name + ".lock.reap").exists()


# ---------------- recuperatore
def test_stale_reaper_marker_does_not_block_recovery(book):
    b, path = book
    _write_lock(path, _dead_pid(), None)
    reap = path.with_name(path.name + ".lock.reap")
    reap.write_text("")
    old = time.time() - 60
    os.utime(reap, (old, old))
    assert b.ingest(_ev(1))["state"] == "CONFIRMED" and not reap.exists()


def test_fresh_reaper_marker_defers_recovery_without_corrupting(book):
    b, path = book
    lk = _write_lock(path, _dead_pid(), None)
    reap = path.with_name(path.name + ".lock.reap")
    reap.write_text("")
    with pytest.raises(TimeoutError):
        b.ingest(_ev(1))
    assert lk.exists()                                          # un recupero e' in corso altrove: nessuna rimozione concorrente
    reap.unlink()
    assert b.ingest(_ev(1))["state"] == "CONFIRMED"


def test_recovery_never_removes_a_lock_replaced_after_examination(book, monkeypatch):
    b, path = book
    lk = _write_lock(path, _dead_pid(), None, token="T-ORFANO")
    real = sv._holder
    calls = {"n": 0}

    def holder_then_replace(p):
        calls["n"] += 1
        r = real(p)
        if calls["n"] == 1:                                      # dopo il primo esame il lock viene ripreso da un processo vivo
            lk.write_text(json.dumps({"pid": os.getpid(), "pid_ctime": rl._pid_ctime(os.getpid()), "token": "T-NUOVO"}))
        return r
    monkeypatch.setattr(sv, "_holder", holder_then_replace)
    assert sv._recover_if_orphan(lk) is True                    # chiede di riprovare...
    assert lk.exists() and json.loads(lk.read_text())["token"] == "T-NUOVO"     # ...ma non ha rimosso il lock nuovo


# ---------------- processi reali in corsa su un orfano: nessun aggiornamento perso
def test_real_processes_racing_on_an_orphan_lose_no_update(tmp_path):
    path = tmp_path / "state.json"
    TradingSupervisor(path)
    _write_lock(path, _dead_pid(), None, token="T-ORFANO")
    script = textwrap.dedent('''
        import sys
        sys.path.insert(0, %r)
        from trading_v1.supervisor import TradingSupervisor
        base = int(sys.argv[2])
        for k in range(12):
            e = {"kind": "POSITION", "client_id": "ticket:%%d" %% (base * 100 + k), "ticket": base * 100 + k, "position_id": base * 100 + k, "strategy_id": "S"}
            TradingSupervisor(sys.argv[1]).ingest(e)
    ''' % str(SERVER))
    procs = [subprocess.Popen([sys.executable, "-I", "-c", script, str(path), str(i)], stderr=subprocess.PIPE, text=True) for i in range(6)]
    errs = [p.communicate(timeout=120)[1] for p in procs]
    assert [p.returncode for p in procs] == [0] * 6, errs
    assert len(TradingSupervisor(path).projection()["records"]) == 72
    assert not _lock(path).exists() and not path.with_name(path.name + ".lock.reap").exists()


# ---------------- nessun secondo sistema di lease
def test_supervisor_reuses_the_existing_lease_liveness_logic():
    src = (SERVER / "trading_v1" / "supervisor.py").read_text(encoding="utf-8")
    assert sv._rl is rl and "_rl._owner_alive" in src and "_rl._pid_ctime" in src
    assert "OpenProcess" not in src and "os.kill" not in src
