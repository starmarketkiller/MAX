"""Round R F10 (VEGETA Round Q): l'esito del cleanup di un'acquisizione tardiva deve essere VERITIERO, OSSERVABILE e con limite SEPARATO;
contesa e recupero MULTIPROCESSO senza mai togliere il lock di un altro possessore vivo.
Prove REALI: processi Windows veri (Popen). Prove SIMULATE: orologio finto (`_Clock`), fallimento del rilascio iniettato."""
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from orchestrator_v1.core import identity_lock as il  # noqa: E402

SERVER = Path(__file__).resolve().parents[1]


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.now += max(float(s), 0.001)

    def __getattr__(self, name):
        return getattr(time, name)


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(il, "time", c)
    return c


@pytest.fixture
def lk(tmp_path):
    return tmp_path / "r.lock"


@pytest.fixture(autouse=True)
def _clean_registry():
    getattr(il, "_LATE_LEFTOVERS", {}).clear()
    yield
    getattr(il, "_LATE_LEFTOVERS", {}).clear()


def _late(lk, clock, monkeypatch, advance=6.0):
    real_publish = il.publish

    def slow_publish(path, payload):
        clock.now += advance
        return real_publish(path, payload)
    monkeypatch.setattr(il, "publish", slow_publish)


def _raise_late(lk):
    with pytest.raises(il.LateAcquisitionError) as ei:
        with il.IdentityLock(lk, timeout=5):
            pytest.fail("acquisizione tardiva accettata")
    return ei.value


# ============================================================ esito veritiero (in processo, tempo finto)
def test_r_f10_late_acquisition_with_successful_cleanup_says_so_and_leaves_nothing(lk, clock, monkeypatch):
    _late(lk, clock, monkeypatch)
    e = _raise_late(lk)
    assert isinstance(e, TimeoutError)                              # compatibile con chi gia' cattura TimeoutError
    assert e.cleanup_removed is True and e.residual == "none"
    assert "lock removed" in str(e) and "FAILED" not in str(e)
    assert not lk.exists() and il.late_leftovers() == {}


def test_r_f10_late_acquisition_with_failed_cleanup_never_claims_a_release(lk, clock, monkeypatch):
    _late(lk, clock, monkeypatch)
    monkeypatch.setattr(il, "remove_if_token", lambda *a, **k: False)
    e = _raise_late(lk)
    assert e.cleanup_removed is False and e.residual == "own_leftover"
    assert "FAILED" in str(e) and "NOT released" in str(e) and "lock removed" not in str(e)
    assert "own_leftover" in str(e)
    assert lk.exists() and str(lk) not in il._HELD                  # il residuo e' sul disco e NON e' un lock «tenuto»


def test_r_f10_the_leftover_is_observable_until_it_is_recovered(lk, clock, monkeypatch):
    _late(lk, clock, monkeypatch)
    real_remove = il.remove_if_token
    monkeypatch.setattr(il, "remove_if_token", lambda *a, **k: False)
    _raise_late(lk)
    tok = il.holder(lk)["token"]
    assert il.late_leftovers() == {str(lk): tok}
    monkeypatch.setattr(il, "remove_if_token", real_remove)
    monkeypatch.undo()
    clock2 = _Clock()
    monkeypatch.setattr(il, "time", clock2)
    with il.IdentityLock(lk, timeout=5):                            # lo stesso processo lo recupera
        assert il.holder(lk)["token"] != tok
    assert not lk.exists() and il.late_leftovers() == {}            # recuperato: non e' piu' osservato come residuo


def test_r_f10_cleanup_uses_its_own_separate_limit_not_the_remaining_original_deadline(lk, clock, monkeypatch):
    seen = []
    real_remove = il.remove_if_token

    def spy(path, token, **kw):
        seen.append((dict(kw), clock.now))
        return real_remove(path, token, **kw)
    _late(lk, clock, monkeypatch)
    monkeypatch.setattr(il, "remove_if_token", spy)
    e = _raise_late(lk)
    (kw, at), = seen
    assert kw["timeout"] == il.CLEANUP_TIMEOUT_S and e.cleanup_limit_s == il.CLEANUP_TIMEOUT_S
    assert kw["deadline"] == pytest.approx(at + il.CLEANUP_TIMEOUT_S)    # relativo ad ADESSO, non alla deadline originale (gia' scaduta)
    assert kw["deadline"] > at                                           # una deadline gia' scaduta renderebbe il rilascio un no-op


def test_r_f10_a_cleanup_that_keeps_failing_stops_at_its_own_limit(lk, clock, monkeypatch):
    real_unlink = Path.unlink

    def unlink(self, *a, **k):
        if str(self) == str(lk):
            raise PermissionError("in uso")
        return real_unlink(self, *a, **k)
    _late(lk, clock, monkeypatch)
    monkeypatch.setattr(Path, "unlink", unlink)
    start = {}
    real_remove = il.remove_if_token

    def timed(path, token, **kw):
        start["t"] = clock.now
        return real_remove(path, token, **kw)
    monkeypatch.setattr(il, "remove_if_token", timed)
    e = _raise_late(lk)
    assert e.cleanup_removed is False and e.residual == "own_leftover"
    assert clock.now - start["t"] <= il.CLEANUP_TIMEOUT_S + 0.5        # niente retry indefiniti: il limite separato vale


def test_r_f10_a_foreign_holder_after_a_failed_cleanup_is_classified_foreign_and_never_touched(lk, clock, monkeypatch):
    _late(lk, clock, monkeypatch)

    def racing_remove(path, token, **kw):
        os.unlink(str(path))                                           # il nostro lock sparisce...
        payload = il._identity_payload("lock", "ALTRUI-TOKEN")
        assert _REAL_PUBLISH(path, payload)                               # ...e un altro possessore pubblica il proprio (pubblicazione vera)
        return False
    monkeypatch.setattr(il, "remove_if_token", racing_remove)
    e = _raise_late(lk)
    assert e.residual == "foreign" and e.cleanup_removed is False
    assert il.holder(lk)["token"] == "ALTRUI-TOKEN"                    # il lock di un altro NON e' stato toccato
    assert il.late_leftovers() == {}


_REAL_PUBLISH = il.publish


def test_r_f10_an_ordinary_timeout_is_not_reported_as_a_late_acquisition(lk, clock):
    il.publish(lk, il._identity_payload("lock", "ALTRO"))
    il._HELD.add(str(lk))                                             # un possessore VIVO e attivo (non un residuo recuperabile)
    try:
        with pytest.raises(TimeoutError) as ei:
            with il.IdentityLock(lk, timeout=0.05):
                pass
    finally:
        il._HELD.discard(str(lk))
    assert not isinstance(ei.value, il.LateAcquisitionError)


# ============================================================ MULTIPROCESSO REALE
HOLDER = textwrap.dedent('''
    import sys
    sys.path.insert(0, @SERVER@)
    from pathlib import Path
    from orchestrator_v1.core import identity_lock as il
    calls = {"n": 0}
    def fake_expired(d):
        calls["n"] += 1
        return calls["n"] >= 2          # 1a verifica (prima di tentare): non scaduta; 2a (dopo la pubblicazione): scaduta
    il._expired = fake_expired
    il.remove_if_token = lambda *a, **k: False       # il rilascio tardivo FALLISCE: resta un residuo
    try:
        with il.IdentityLock(Path(@LOCK@), timeout=5):
            print("ACQUIRED", flush=True)
    except il.LateAcquisitionError as e:
        print("LATE", e.cleanup_removed, e.residual, flush=True)
    sys.stdin.readline()                              # resta VIVO finche' il padre non chiude lo stdin
''')

WORKER = textwrap.dedent('''
    import sys, time
    sys.path.insert(0, @SERVER@)
    from pathlib import Path
    from orchestrator_v1.core import identity_lock as il
    lock, cnt = Path(@LOCK@), Path(@CNT@)
    bad = 0
    for _ in range(@N@):
        with il.IdentityLock(lock, timeout=60) as L:
            h = il.holder(lock)
            if not h or h["token"] != L.token:
                bad += 1
            v = int(cnt.read_text() or 0)
            time.sleep(0.002)
            cnt.write_text(str(v + 1))
            h2 = il.holder(lock)
            if not h2 or h2["token"] != L.token:
                bad += 1
    print(bad, flush=True)
''')

DEAD = textwrap.dedent('''
    import os, sys
    sys.path.insert(0, @SERVER@)
    from pathlib import Path
    from orchestrator_v1.core import identity_lock as il
    with il.IdentityLock(Path(@LOCK@), timeout=5):
        print("HELD", flush=True)
        os._exit(0)                                   # muore TENENDO il lock: lascia un residuo di un possessore morto
''')

PROBE = textwrap.dedent('''
    import sys
    sys.path.insert(0, @SERVER@)
    from pathlib import Path
    from orchestrator_v1.core import identity_lock as il
    try:
        with il.IdentityLock(Path(@LOCK@), timeout=@T@):
            print("ACQUIRED")
    except TimeoutError:
        print("BUSY")
''')


def _src(template, **kw):
    s = template.replace("@SERVER@", repr(str(SERVER)))
    for k, v in kw.items():
        s = s.replace("@%s@" % k, repr(v) if not isinstance(v, (int, float)) else str(v))
    return s


def _run(template, timeout=90, **kw):
    r = subprocess.run([sys.executable, "-I", "-c", _src(template, **kw)], capture_output=True, text=True, timeout=timeout)
    assert r.returncode == 0, r.stderr[-800:]
    return r.stdout.strip()


def test_r_f10_real_process_a_leftover_of_a_live_owner_is_never_removed_by_another_process_then_recovered_after_its_death(lk):
    child = subprocess.Popen([sys.executable, "-I", "-c", _src(HOLDER, LOCK=str(lk))], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline().split() == ["LATE", "False", "own_leftover"]
        before = il.holder(lk)
        assert before and before["pid"] == child.pid
        assert _run(PROBE, LOCK=str(lk), T=1.0) == "BUSY"                      # il possessore e' VIVO: il suo residuo non si toglie
        assert _run(PROBE, LOCK=str(lk), T=1.0) == "BUSY"
        assert il.holder(lk) == before                                       # intatto: stesso token, stesso pid
    finally:
        child.stdin.close()
        child.wait(timeout=30)
    assert _run(PROBE, LOCK=str(lk), T=10.0) == "ACQUIRED"                   # morto il possessore, il residuo si recupera
    assert not lk.exists()


def test_r_f10_real_processes_contention_is_mutually_exclusive_and_nobody_sees_a_foreign_token(lk, tmp_path):
    cnt = tmp_path / "count.txt"
    cnt.write_text("0")
    n, procs = 12, 4
    ps = [subprocess.Popen([sys.executable, "-I", "-c", _src(WORKER, LOCK=str(lk), CNT=str(cnt), N=n)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
          for _ in range(procs)]
    outs = [p.communicate(timeout=180) for p in ps]
    assert all(p.returncode == 0 for p in ps), [o[1][-300:] for o in outs]
    assert [o[0].strip() for o in outs] == ["0"] * procs                    # nessun processo ha mai visto il token di un altro dentro la sua sezione
    assert int(cnt.read_text()) == n * procs                                 # nessun aggiornamento perso: esclusione reciproca reale
    assert not lk.exists()


def test_r_f10_real_processes_recover_a_dead_owner_concurrently_without_removing_each_others_locks(lk, tmp_path):
    assert _run(DEAD, LOCK=str(lk)) == "HELD"
    dead = il.holder(lk)
    assert dead is not None
    cnt = tmp_path / "count.txt"
    cnt.write_text("0")
    n, procs = 6, 3
    ps = [subprocess.Popen([sys.executable, "-I", "-c", _src(WORKER, LOCK=str(lk), CNT=str(cnt), N=n)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
          for _ in range(procs)]
    outs = [p.communicate(timeout=180) for p in ps]
    assert all(p.returncode == 0 for p in ps), [o[1][-300:] for o in outs]
    assert [o[0].strip() for o in outs] == ["0"] * procs
    assert int(cnt.read_text()) == n * procs
    assert not lk.exists()
