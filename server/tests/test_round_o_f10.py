"""Round O F10 - proprieta' ATOMICA dei lock: il rilascio non sposta ne' altera il lock prima di aver confermato il token; verifica e modifica
appartengono alla stessa sezione protetta da un lock del sistema operativo; la sezione si libera se il processo muore. Prove con thread e
PROCESSI REALI, isolate nelle cartelle temporanee. Nessun processo protetto viene toccato."""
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

SERVER = Path(__file__).resolve().parents[1]


def _payload(token, pid=None):
    pid, ctime = (os.getpid(), il.self_identity()[1]) if pid is None else (pid, None)
    return {"pid": pid, "pid_ctime": ctime, "token": token, "created_at": time.time(), "kind": "lock"}


@pytest.fixture
def lk(tmp_path):
    return tmp_path / "x.lock"


def _snapshot(p: Path):
    st = p.stat()
    return (p.read_bytes(), st.st_size, getattr(st, "st_ino", 0), st.st_mtime_ns)


# ---------------------------------------------------------------- rilascio con token diverso: nessuna finestra, nessuna alterazione
def test_wrong_token_release_never_makes_the_lock_absent_or_changes_it(lk):
    assert il.publish(lk, _payload("OWNER"))
    before = _snapshot(lk)
    seen_absent, stop = [], threading.Event()

    def watcher():
        while not stop.is_set():
            if not lk.exists():
                seen_absent.append(time.perf_counter())

    t = threading.Thread(target=watcher, daemon=True)
    t.start()
    try:
        results = [il.remove_if_token(lk, "INTRUSO") for _ in range(2500)]
    finally:
        stop.set(); t.join(timeout=5)
    assert not any(results)
    assert seen_absent == [], "il lock risulta assente durante un rilascio con token sbagliato (spostato prima della verifica)"
    assert _snapshot(lk) == before
    assert not list(lk.parent.glob("*.reaped"))


def test_concurrent_acquirer_never_wins_during_foreign_token_release_attempts(lk):
    assert il.publish(lk, _payload("OWNER"))
    stop = threading.Event()
    stolen = []

    def attacker():
        while not stop.is_set():
            il.remove_if_token(lk, "INTRUSO")

    def acquirer():
        while not stop.is_set():
            if il.publish(lk, _payload("NUOVO")):
                stolen.append(1)
                return

    threads = [threading.Thread(target=attacker, daemon=True) for _ in range(3)] + [threading.Thread(target=acquirer, daemon=True) for _ in range(2)]
    for t in threads:
        t.start()
    time.sleep(1.5)
    stop.set()
    for t in threads:
        t.join(timeout=5)
    assert stolen == [], "un acquirente ha ottenuto il lock mentre un titolare valido lo teneva"
    assert il.holder(lk)["token"] == "OWNER"


def test_valid_token_release_removes_the_lock_and_an_absent_lock_is_not_an_error(lk):
    assert il.publish(lk, _payload("OWNER"))
    assert il.remove_if_token(lk, "OWNER") is True
    assert not lk.exists()
    assert il.remove_if_token(lk, "OWNER") is True          # gia' assente: nessun errore, nessun effetto


@pytest.mark.parametrize("token", [None, "", 0, 7, b"OWNER", ["OWNER"]])
def test_release_requires_a_non_empty_string_token(lk, token):
    assert il.publish(lk, _payload("OWNER"))
    before = _snapshot(lk)
    assert il.remove_if_token(lk, token) is False
    assert _snapshot(lk) == before


@pytest.mark.parametrize("body", ["", "{", "[]", json.dumps({"pid": 1}), json.dumps({"token": "x"}), "\x00\x01"])
def test_release_of_a_file_without_valid_identity_is_refused_and_untouched(lk, body):
    lk.write_text(body, encoding="utf-8")
    before = _snapshot(lk)
    assert il.remove_if_token(lk, "OWNER") is False
    assert _snapshot(lk) == before


def test_release_of_a_directory_in_place_of_the_lock_is_refused(lk):
    lk.mkdir()
    assert il.remove_if_token(lk, "OWNER") is False
    assert lk.is_dir()


# ---------------------------------------------------------------- verifica e modifica nella stessa sezione protetta
def test_no_action_without_the_protected_section_threads(lk):
    assert il.publish(lk, _payload("OWNER"))
    started, release = threading.Event(), threading.Event()

    def holder_of_the_guard():
        with il.mutation_guard(lk):
            started.set()
            release.wait(10)

    t = threading.Thread(target=holder_of_the_guard, daemon=True)
    t.start()
    assert started.wait(5)
    try:
        assert il.remove_if_token(lk, "OWNER", timeout=0.3) is False      # non puo' agire senza la sezione: fail-closed
        assert lk.exists() and il.holder(lk)["token"] == "OWNER"
    finally:
        release.set(); t.join(timeout=5)
    assert il.remove_if_token(lk, "OWNER") is True


def test_no_action_without_the_protected_section_real_process(lk, tmp_path):
    assert il.publish(lk, _payload("OWNER"))
    ready = tmp_path / "ready"
    script = textwrap.dedent("""
        import sys, time
        sys.path.insert(0, %r)
        from pathlib import Path
        from orchestrator_v1.core import identity_lock as il
        with il.mutation_guard(Path(%r)):
            Path(%r).write_text("1")
            time.sleep(30)
    """) % (str(SERVER), str(lk), str(ready))
    p = subprocess.Popen([sys.executable, "-I", "-c", script], stderr=subprocess.PIPE, text=True)
    try:
        for _ in range(200):
            if ready.exists():
                break
            time.sleep(0.05)
        assert ready.exists(), "il processo non ha preso la sezione protetta"
        t0 = time.monotonic()
        assert il.remove_if_token(lk, "OWNER", timeout=0.5) is False
        assert time.monotonic() - t0 < 5
        assert il.holder(lk)["token"] == "OWNER"
    finally:
        p.kill(); p.wait()


def test_the_protected_section_is_freed_when_its_holder_process_is_killed(lk, tmp_path):
    """Interruzione durante rilascio/recupero: il lock del sistema operativo non lascia residui da recuperare."""
    assert il.publish(lk, _payload("OWNER"))
    ready = tmp_path / "ready2"
    script = textwrap.dedent("""
        import sys, time
        sys.path.insert(0, %r)
        from pathlib import Path
        from orchestrator_v1.core import identity_lock as il
        with il.mutation_guard(Path(%r)):
            Path(%r).write_text("1")
            time.sleep(60)
    """) % (str(SERVER), str(lk), str(ready))
    p = subprocess.Popen([sys.executable, "-I", "-c", script], stderr=subprocess.PIPE, text=True)
    for _ in range(200):
        if ready.exists():
            break
        time.sleep(0.05)
    assert ready.exists()
    p.kill(); p.wait()
    t0 = time.monotonic()
    assert il.remove_if_token(lk, "OWNER", timeout=5) is True            # la sezione e' di nuovo disponibile subito
    assert time.monotonic() - t0 < 4 and not lk.exists()


def test_mutation_guard_times_out_instead_of_blocking_forever(lk):
    started, release = threading.Event(), threading.Event()

    def hold():
        with il.mutation_guard(lk):
            started.set(); release.wait(10)

    t = threading.Thread(target=hold, daemon=True); t.start(); assert started.wait(5)
    try:
        with pytest.raises(TimeoutError):
            with il.mutation_guard(lk, timeout=0.2):
                pass
    finally:
        release.set(); t.join(timeout=5)


# ---------------------------------------------------------------- vitalita' ignota / recupero concorrente
def test_unknown_liveness_does_not_let_another_subject_remove_or_recover(lk, monkeypatch):
    other = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)"])
    try:
        time.sleep(0.3)
        assert il.publish(lk, {"pid": other.pid, "pid_ctime": None, "token": "T-ALTRO", "created_at": time.time(), "kind": "lock"})
        monkeypatch.setattr(il, "process_state", lambda pid: il.UNKNOWN)
        before = _snapshot(lk)
        assert il.recover_if_dead(lk) is False
        assert il.remove_if_token(lk, "INTRUSO") is False
        assert _snapshot(lk) == before
    finally:
        other.kill(); other.wait()


def test_recovery_of_a_dead_owner_removes_only_the_examined_lock(lk, monkeypatch):
    dead = subprocess.Popen([sys.executable, "-I", "-c", "pass"]); dead.wait()
    assert il.publish(lk, {"pid": dead.pid, "pid_ctime": None, "token": "T-MORTO", "created_at": time.time(), "kind": "lock"})
    real = il.holder_status
    calls = {"n": 0}

    def swapped(path):
        # dopo l'esame del possessore morto e la presa del marcatore, un NUOVO possessore pubblica il proprio lock
        if Path(path) == lk:
            calls["n"] += 1
            if calls["n"] == 3 and lk.exists():
                lk.unlink()
                assert il.publish(lk, _payload("T-NUOVO"))
        return real(path)

    monkeypatch.setattr(il, "holder_status", swapped)
    il.recover_if_dead(lk)
    monkeypatch.setattr(il, "holder_status", real)
    assert lk.exists() and il.holder(lk)["token"] == "T-NUOVO", "il lock del nuovo possessore e' stato rimosso dal recuperatore"


def test_two_recoverers_on_a_dead_owner_leave_exactly_one_removal_and_no_residue(lk):
    dead = subprocess.Popen([sys.executable, "-I", "-c", "pass"]); dead.wait()
    assert il.publish(lk, {"pid": dead.pid, "pid_ctime": None, "token": "T-MORTO", "created_at": time.time(), "kind": "lock"})
    out = []
    barrier = threading.Barrier(4)

    def rec():
        barrier.wait()
        out.append(il.recover_if_dead(lk))

    ts = [threading.Thread(target=rec) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=20)
    assert not lk.exists()
    assert not list(lk.parent.glob("*.reap")) and not list(lk.parent.glob("*.reaped"))
    assert all(x in (True, False) for x in out) and any(out)


def test_identity_lock_context_still_serialises_processes_after_the_change(tmp_path):
    counter = tmp_path / "n.txt"; counter.write_text("0")
    lock = tmp_path / "c.lock"
    script = textwrap.dedent("""
        import sys
        sys.path.insert(0, %r)
        from pathlib import Path
        from orchestrator_v1.core.identity_lock import IdentityLock
        c = Path(%r)
        for _ in range(25):
            with IdentityLock(Path(%r), timeout=30):
                c.write_text(str(int(c.read_text()) + 1))
    """) % (str(SERVER), str(counter), str(lock))
    procs = [subprocess.Popen([sys.executable, "-I", "-c", script], stderr=subprocess.PIPE, text=True) for _ in range(4)]
    errs = [p.communicate(timeout=120)[1] for p in procs]
    assert all(p.returncode == 0 for p in procs), errs
    assert int(counter.read_text()) == 100
    assert not lock.exists()
