"""Round N F10 - ownership e recupero dei lock: nessun recupero per sola anzianita'; vitalita' a tre stati (UNKNOWN non autorizza nulla);
pubblicazione dell'identita' atomica; recuperatore identificato (anche oltre cinque secondi); rilascio legato al possessore; stesso lock per
la telemetria Trading e per il registro dei consumi dell'Analyst. Prove con processi reali, isolate nelle cartelle temporanee."""
import json
import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from orchestrator_v1.core import identity_lock as il  # noqa: E402
from orchestrator_v1.core import resource_lease as rl  # noqa: E402

SERVER = Path(__file__).resolve().parents[1]
IS_NT = os.name == "nt"


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-I", "-c", "pass"])
    p.wait()
    return p.pid


def _sleeper(seconds=60):
    p = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(%d)" % seconds])
    time.sleep(0.3)
    return p


def _put(path, pid, ctime, token="T-EXT", kind="lock"):
    Path(path).write_text(json.dumps({"pid": pid, "pid_ctime": ctime, "token": token, "created_at": time.time(), "kind": kind}), encoding="utf-8")


@pytest.fixture
def lk(tmp_path):
    return tmp_path / "x.lock"


# ---------------- vitalita' a tre stati
def test_process_state_is_three_valued_with_real_processes():
    live = _sleeper()
    try:
        assert il.process_state(live.pid) == il.ALIVE
        assert il.process_state(_dead_pid()) == il.DEAD
    finally:
        live.kill(); live.wait()
    for bad in (0, -1, None, "7", True):
        assert il.process_state(bad) == il.UNKNOWN


@pytest.mark.skipif(not IS_NT, reason="accesso negato su processo di sistema: verificabile su Windows")
def test_access_denied_on_a_real_system_process_is_unknown_never_dead():
    state = il.process_state(4)                      # PID 4 = "System": OpenProcess negato per un processo non privilegiato
    assert state in (il.UNKNOWN, il.ALIVE) and state != il.DEAD


def test_owner_state_creation_time_cases(monkeypatch):
    me = {"pid": os.getpid(), "pid_ctime": rl._pid_ctime(os.getpid())}
    assert il.owner_state(me)[0] == il.ALIVE
    assert il.owner_state({"pid": os.getpid(), "pid_ctime": me["pid_ctime"] - 99})[0] == il.DEAD          # PID riusato
    monkeypatch.setattr(rl, "_pid_ctime", lambda pid: None)
    assert il.owner_state(me)[0] == il.UNKNOWN                                                              # creazione illeggibile: ignoto
    assert il.owner_state({"pid": os.getpid(), "pid_ctime": None})[0] == il.ALIVE                           # senza creazione registrata: non si ruba


@pytest.mark.parametrize("forced,recovered", [(il.DEAD, True), (il.ALIVE, False), (il.UNKNOWN, False)])
def test_only_a_confirmed_dead_owner_authorizes_recovery(lk, monkeypatch, forced, recovered):
    _put(lk, _dead_pid(), None)
    monkeypatch.setattr(il, "process_state", lambda pid: forced)
    assert il.recover_if_dead(lk) is recovered
    assert lk.exists() is (not recovered)


def test_unknown_liveness_never_authorizes_a_new_acquisition(lk, monkeypatch):
    _put(lk, 123456, None, token="T-IGNOTO")
    monkeypatch.setattr(il, "process_state", lambda pid: il.UNKNOWN)
    with pytest.raises(TimeoutError):
        with il.IdentityLock(lk, timeout=0.3, label="t"):
            pass
    assert json.loads(lk.read_text())["token"] == "T-IGNOTO"


def test_age_alone_never_recovers_anything(lk):
    _put(lk, os.getpid(), rl._pid_ctime(os.getpid()), token="T-VIVO")
    il._HELD.add(str(lk))
    try:
        old = time.time() - 30 * 86400
        os.utime(lk, (old, old))
        assert il.recover_if_dead(lk) is False and lk.exists()
    finally:
        il._HELD.discard(str(lk))
    src = (SERVER / "orchestrator_v1" / "core" / "identity_lock.py").read_text(encoding="utf-8")
    assert "st_mtime" not in src and "getmtime" not in src and "STALE" not in src and "stale" not in src.replace("stale_", "")


@pytest.mark.parametrize("body", ["", "x", "[]", '{"pid": "7", "token": "t"}', '{"pid": 7}', "{"])
def test_lockfile_without_valid_identity_is_unknown_and_not_removed(lk, body):
    lk.write_text(body)
    assert il.holder_status(lk)[0] == il.INVALID
    assert il.recover_if_dead(lk) is False and lk.exists()


def test_legacy_directory_lock_is_not_removed(lk):
    lk.mkdir()
    assert il.holder_status(lk)[0] == il.INVALID and il.recover_if_dead(lk) is False and lk.is_dir()


# ---------------- pubblicazione dell'identita': mai un lockfile senza identita' completa
def test_a_reader_never_sees_a_lockfile_without_complete_identity(lk):
    stop, bad, seen = threading.Event(), [], [0]

    def reader():
        while not stop.is_set():
            try:
                raw = lk.read_text(encoding="utf-8")
            except FileNotFoundError:
                continue
            except OSError:
                continue
            seen[0] += 1
            try:
                d = json.loads(raw)
                if not (d.get("pid") and d.get("token") and "pid_ctime" in d):
                    bad.append(raw)
            except ValueError:
                bad.append(raw)
    t = threading.Thread(target=reader); t.start()
    try:
        for _ in range(300):
            with il.IdentityLock(lk, timeout=5, label="t"):
                pass
    finally:
        stop.set(); t.join()
    assert bad == [] and seen[0] > 0


def test_lock_is_never_created_by_an_exclusive_open_then_write():
    src = (SERVER / "orchestrator_v1" / "core" / "identity_lock.py").read_text(encoding="utf-8")
    assert "O_EXCL" not in src and "os.link(tmp, p)" in src


# ---------------- recuperatore identificato
def test_paused_live_recoverer_is_never_overtaken_beyond_five_seconds(lk, tmp_path):
    """Un recuperatore vivo e in pausa per oltre 5 s (la vecchia soglia di anzianita') mantiene il marcatore: un secondo recuperatore non lo scavalca."""
    _put(lk, _dead_pid(), None, token="T-ORFANO")
    ready = tmp_path / "ready"
    script = textwrap.dedent('''
        import sys, time
        sys.path.insert(0, %r)
        from pathlib import Path
        from orchestrator_v1.core import identity_lock as il
        real = il.remove_if_token
        def paused(path, token, **kw):          # Round P: remove_if_token riceve ora `deadline=` (stessa semantica, firma estesa)
            Path(%r).write_text("1")
            time.sleep(7)                       # pausa del recuperatore dopo aver preso il marcatore, prima di agire
            return real(path, token, **kw)
        il.remove_if_token = paused
        print(il.recover_if_dead(Path(%r)))
    ''' % (str(SERVER), str(ready), str(lk)))
    p = subprocess.Popen([sys.executable, "-I", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        t0 = time.time()
        while not ready.exists() and time.time() - t0 < 60:
            time.sleep(0.05)
        assert ready.exists()
        time.sleep(5.6)                                                      # oltre la soglia storica di 5 s
        reap = lk.with_name(lk.name + ".reap")
        assert reap.exists() and il.holder(reap)["pid"] == p.pid
        assert il.recover_if_dead(lk) is False                              # il secondo recuperatore non scavalca
        assert json.loads(lk.read_text())["token"] == "T-ORFANO" and il.holder(reap)["pid"] == p.pid
        out, err = p.communicate(timeout=60)
    finally:
        if p.poll() is None:
            p.kill(); p.wait()
    assert out.strip() == "True", err
    assert not lk.exists() and not lk.with_name(lk.name + ".reap").exists()


def test_recoverer_that_lost_its_marker_does_not_touch_the_lock(lk, monkeypatch):
    _put(lk, _dead_pid(), None, token="T-ORFANO")
    real_take = il.take_reaper

    def take_then_lose(reap, deadline=None):         # Round P: take_reaper riceve ora la deadline (firma estesa)
        tok = real_take(reap, deadline)
        _put(reap, os.getpid(), rl._pid_ctime(os.getpid()), token="T-ALTRO-RECUPERATORE", kind="reaper")     # il marcatore passa a un altro
        return tok
    monkeypatch.setattr(il, "take_reaper", take_then_lose)
    assert il.recover_if_dead(lk) is False
    assert json.loads(lk.read_text())["token"] == "T-ORFANO"


def test_reaper_marker_is_released_only_by_its_owner(lk):
    reap = lk.with_name(lk.name + ".reap")
    tok = il.take_reaper(reap)
    assert tok and il.holder(reap)["token"] == tok
    il.release_reaper(reap, "T-NON-MIO")
    assert reap.exists()
    il.release_reaper(reap, tok)
    assert not reap.exists()


def test_dead_recoverer_marker_is_recovered_live_one_is_not(lk):
    reap = lk.with_name(lk.name + ".reap")
    _put(reap, _dead_pid(), None, token="T-MORTO", kind="reaper")
    tok = il.take_reaper(reap)
    assert tok and il.holder(reap)["token"] == tok
    il.release_reaper(reap, tok)
    live = _sleeper()
    try:
        _put(reap, live.pid, rl._pid_ctime(live.pid), token="T-VIVO", kind="reaper")
        assert il.take_reaper(reap) is None and il.holder(reap)["token"] == "T-VIVO"
    finally:
        live.kill(); live.wait()


def test_removal_puts_back_a_lock_that_is_not_the_one_examined(lk):
    _put(lk, os.getpid(), rl._pid_ctime(os.getpid()), token="T-NUOVO")
    assert il.remove_if_token(lk, "T-ESAMINATO") is False
    assert json.loads(lk.read_text())["token"] == "T-NUOVO" and not list(lk.parent.glob("*.reaped"))


# ---------------- mutua esclusione e crash con processi reali
def test_real_processes_keep_mutual_exclusion_on_a_shared_counter(tmp_path):
    lock, counter = tmp_path / "c.lock", tmp_path / "counter.txt"
    counter.write_text("0")
    script = textwrap.dedent('''
        import sys
        sys.path.insert(0, %r)
        from pathlib import Path
        from orchestrator_v1.core import identity_lock as il
        c = Path(%r)
        for _ in range(25):
            with il.IdentityLock(Path(%r), timeout=60, label="t"):
                n = int(c.read_text())            # lettura-modifica-scrittura NON atomica: corretta solo con esclusione reale
                c.write_text(str(n + 1))
    ''' % (str(SERVER), str(counter), str(lock)))
    procs = [subprocess.Popen([sys.executable, "-I", "-c", script], stderr=subprocess.PIPE, text=True) for _ in range(5)]
    errs = [p.communicate(timeout=240)[1] for p in procs]
    assert [p.returncode for p in procs] == [0] * 5, errs
    assert int(counter.read_text()) == 125 and not lock.exists() and not lock.with_name(lock.name + ".reap").exists()


def test_a_process_that_crashes_while_holding_the_lock_leaves_a_recoverable_orphan(tmp_path):
    lock = tmp_path / "crash.lock"
    script = textwrap.dedent('''
        import os, sys
        sys.path.insert(0, %r)
        from pathlib import Path
        from orchestrator_v1.core import identity_lock as il
        l = il.IdentityLock(Path(%r), timeout=5, label="t"); l.__enter__()
        os._exit(7)                                # crash dentro la sezione critica, senza rilascio
    ''' % (str(SERVER), str(lock)))
    p = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True, timeout=60)
    assert p.returncode == 7 and lock.exists()
    t0 = time.monotonic()
    with il.IdentityLock(lock, timeout=10, label="t"):
        assert il.holder(lock)["pid"] == os.getpid()
    assert time.monotonic() - t0 < 5 and not lock.exists()


def test_release_is_bound_to_the_owner_token(lk):
    with il.IdentityLock(lk, timeout=5, label="t"):
        _put(lk, os.getpid(), None, token="T-ALTRUI")
    assert json.loads(lk.read_text())["token"] == "T-ALTRUI"


def test_one_lock_implementation_serves_trading_telemetry_and_analyst_grants():
    sup = (SERVER / "trading_v1" / "supervisor.py").read_text(encoding="utf-8")
    grants = (SERVER / "agents" / "analyst_grants.py").read_text(encoding="utf-8")
    assert "_il.IdentityLock" in sup and "IdentityLock" in grants
    for src in (sup, grants):
        assert "O_EXCL" not in src
    assert "REAPER_STALE_S" not in sup and "LOCK_STALE_S" not in sup


def test_own_leftover_of_a_finished_section_is_recovered_but_a_held_lock_is_not(lk):
    """Residuo del NOSTRO processo (cancellazione fallita): non e' tenuto da nessun thread, si recupera. Un lock tenuto davvero no."""
    _put(lk, os.getpid(), rl._pid_ctime(os.getpid()), token="T-RESIDUO")
    with il.IdentityLock(lk, timeout=3, label="t"):
        assert il.holder(lk)["token"] != "T-RESIDUO"
    with il.IdentityLock(lk, timeout=3, label="t"):
        with pytest.raises(TimeoutError):
            with il.IdentityLock(lk, timeout=0.3, label="t2"):         # stesso thread e percorso (RLock rientrante): il file e' tenuto
                pass


def test_threads_keep_mutual_exclusion_on_a_shared_counter(tmp_path):
    lock, counter = tmp_path / "t.lock", {"n": 0}
    errors = []

    def work():
        try:
            for _ in range(40):
                with il.IdentityLock(lock, timeout=30, label="t"):
                    n = counter["n"]
                    time.sleep(0)
                    counter["n"] = n + 1
        except BaseException as e:                              # noqa: BLE001
            errors.append(repr(e))
    ts = [threading.Thread(target=work) for _ in range(8)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert errors == [] and counter["n"] == 320
