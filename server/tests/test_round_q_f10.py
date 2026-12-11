"""Round Q01 - F10: un'acquisizione che RIESCE dopo la deadline e' un fallimento, e si rilascia.

Il verdetto indipendente sul Round P non escludeva il caso «acquisizione riuscita dopo la scadenza» (la deadline era controllata solo quando
`publish` falliva). Qui il tempo e' DETERMINISTICO: `identity_lock.time` e' sostituito da un orologio finto (monotonic/sleep controllati), cosi' ogni
scenario («la scadenza arriva mentre si aspetta il lock di thread», «publish riesce dopo la scadenza», «esattamente alla scadenza», «un istante prima»)
e' riproducibile senza attese reali. La contesa vera e la riacquisizione da un SECONDO PROCESSO usano processi reali (tempo massimo sul sottoprocesso).
Tutto in cartelle temporanee; nessun processo protetto viene toccato."""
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


class _Clock:
    """Sostituto di `identity_lock.time`: monotonic() e sleep() sono controllati; tutto il resto e' il modulo `time` vero."""

    def __init__(self):
        self.now = 1000.0
        self.sleeps = 0

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.sleeps += 1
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
    return tmp_path / "q.lock"


class _SlowLock:
    """Lock di thread che, quando lo si prende, fa trascorrere `adv` secondi sull'orologio finto (l'attesa consuma la deadline)."""

    def __init__(self, inner, clock, adv):
        self.inner, self.clock, self.adv = inner, clock, adv

    def acquire(self, *a, **kw):
        r = self.inner.acquire(*a, **kw)
        self.clock.now += self.adv
        return r

    def release(self):
        self.inner.release()


def _thread_lock_is_free(path):
    """Il lock di thread e' un RLock RIENTRANTE: dallo stesso thread si riacquisisce sempre. Si prova quindi da un ALTRO thread."""
    res = {}

    def probe():
        t = il.thread_lock(Path(path))
        ok = t.acquire(blocking=False)
        if ok:
            t.release()
        res["ok"] = ok
    th = threading.Thread(target=probe)
    th.start()
    th.join(5)
    assert not th.is_alive()
    return res["ok"]


ILPROBE = textwrap.dedent('''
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

GPROBE = textwrap.dedent('''
    import sys
    sys.path.insert(0, @SERVER@)
    from pathlib import Path
    from orchestrator_v1.core import identity_lock as il
    try:
        with il.mutation_guard(Path(@LOCK@), timeout=@T@):
            print("ACQUIRED")
    except TimeoutError:
        print("BUSY")
''')


def _second_process(template, lock, timeout=3.0):
    src = template.replace("@SERVER@", repr(str(SERVER))).replace("@LOCK@", repr(str(lock))).replace("@T@", repr(timeout))
    try:
        r = subprocess.run([sys.executable, "-I", "-c", src], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        pytest.fail("il secondo processo non e' terminato (attesa indefinita)")
    assert r.returncode == 0, r.stderr[-600:]
    return r.stdout.strip()


# ============================================================ IdentityLock: la scadenza vale anche per il PRIMO tentativo e per l'esito
def test_q01_acquisition_inside_the_deadline_succeeds_and_releases(lk, clock):
    """Contrasto positivo: nessun ritardo = acquisizione normale, rilascio normale."""
    with il.IdentityLock(lk, timeout=5):
        assert lk.exists()
        assert il.holder(lk)["pid"] == os.getpid()
    assert not lk.exists()
    assert _thread_lock_is_free(lk)


def test_q01_deadline_consumed_while_waiting_for_the_thread_lock_is_refused_before_any_io(lk, clock, monkeypatch):
    """La scadenza e' arrivata mentre si aspettava il lock di thread: PRIMA nessun controllo, si pubblicava comunque (acquisizione tardiva)."""
    real = il.thread_lock(lk)
    monkeypatch.setattr(il, "thread_lock", lambda p: _SlowLock(real, clock, 6.0))
    with pytest.raises(TimeoutError):
        with il.IdentityLock(lk, timeout=5):
            pytest.fail("acquisizione riuscita dopo la deadline")
    assert not lk.exists(), "il lock e' stato pubblicato dopo la scadenza"
    assert _thread_lock_is_free(lk), "il lock di thread non e' stato rilasciato"
    assert str(lk) not in il._HELD


def test_q01_publish_succeeding_after_the_deadline_is_a_failure_and_the_lock_is_released(lk, clock, monkeypatch):
    real_publish = il.publish

    def slow_publish(path, payload):
        clock.now += 5.5                      # la pubblicazione «dura» oltre la deadline di 5 s e poi RIESCE
        return real_publish(path, payload)
    monkeypatch.setattr(il, "publish", slow_publish)
    with pytest.raises(TimeoutError):
        with il.IdentityLock(lk, timeout=5):
            pytest.fail("acquisizione tardiva accettata")
    assert not lk.exists(), "l'acquisizione tardiva non e' stata rilasciata: il lock resta tenuto"
    assert str(lk) not in il._HELD
    assert _thread_lock_is_free(lk)
    monkeypatch.undo()                        # processo indipendente: il lock e' davvero libero
    assert _second_process(ILPROBE, lk) == "ACQUIRED"


def test_q01_boundary_exactly_at_the_deadline_is_expired_and_one_tick_before_is_not(lk, clock, monkeypatch):
    real_publish = il.publish
    for adv, expect_ok in ((5.0, False), (4.999, True)):
        def pub(path, payload, adv=adv):
            clock.now += adv
            return real_publish(path, payload)
        monkeypatch.setattr(il, "publish", pub)
        if expect_ok:
            with il.IdentityLock(lk, timeout=5):
                assert lk.exists()
            assert not lk.exists()
        else:
            with pytest.raises(TimeoutError):
                with il.IdentityLock(lk, timeout=5):
                    pass
            assert not lk.exists()


def test_q01_late_release_that_fails_leaves_only_a_recoverable_own_leftover(lk, clock, monkeypatch):
    """Se anche il rilascio dell'acquisizione tardiva fallisce, il residuo e' NOSTRO e non e' in _HELD: la acquisizione successiva lo recupera."""
    real_publish = il.publish
    real_remove = il.remove_if_token

    def slow_publish(path, payload):
        clock.now += 6
        return real_publish(path, payload)
    monkeypatch.setattr(il, "publish", slow_publish)
    monkeypatch.setattr(il, "remove_if_token", lambda *a, **k: False)
    with pytest.raises(TimeoutError):
        with il.IdentityLock(lk, timeout=5):
            pass
    assert lk.exists() and str(lk) not in il._HELD
    monkeypatch.setattr(il, "remove_if_token", real_remove)
    monkeypatch.setattr(il, "publish", real_publish)
    with il.IdentityLock(lk, timeout=5):                  # recupero del residuo proprio (processo vivo ma non in _HELD)
        assert il.holder(lk)["pid"] == os.getpid()
    assert not lk.exists()


@pytest.mark.parametrize("t", [0, -1, -0.001])
def test_q01_non_positive_timeout_is_refused_before_any_io(lk, clock, t):
    with pytest.raises(TimeoutError):
        with il.IdentityLock(lk, timeout=t):
            pytest.fail("timeout non positivo accettato")
    assert not lk.exists()
    assert _thread_lock_is_free(lk)


def test_q01_negative_timeout_does_not_block_forever_on_a_held_thread_lock(lk):
    """threading.Lock.acquire(timeout=-1) significa «per sempre»: il timeout negativo deve essere rifiutato PRIMA di arrivarci."""
    holder_lock = il.thread_lock(lk)
    holder_lock.acquire()
    out = {}

    def run():
        try:
            with il.IdentityLock(lk, timeout=-1):
                out["r"] = "ACQUIRED"
        except TimeoutError:
            out["r"] = "TIMEOUT"
    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(5)
    holder_lock.release()
    assert not th.is_alive(), "il timeout negativo ha bloccato per sempre"
    assert out.get("r") == "TIMEOUT"


def test_q01_release_always_completes_even_far_beyond_the_deadline(lk, clock):
    """Il rilascio NON e' soggetto alla deadline: un lock preso in tempo viene sempre tolto."""
    with il.IdentityLock(lk, timeout=5):
        clock.now += 10_000
    assert not lk.exists()
    assert _thread_lock_is_free(lk)


def test_q01_live_foreign_owner_contention_is_bounded_by_the_fake_deadline(lk, clock):
    """Contesa vera con un possessore VIVO in un altro processo: tempo finto -> TimeoutError dopo un numero finito di giri, nessun residuo."""
    code = textwrap.dedent('''
        import sys, time
        sys.path.insert(0, %r)
        from pathlib import Path
        from orchestrator_v1.core import identity_lock as il
        with il.IdentityLock(Path(%r), timeout=10):
            print("READY", flush=True)
            time.sleep(25)
    ''') % (str(SERVER), str(lk))
    p = subprocess.Popen([sys.executable, "-I", "-c", code], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "READY"
        before = clock.sleeps
        with pytest.raises(TimeoutError):
            with il.IdentityLock(lk, timeout=1.0):
                pytest.fail("acquisito un lock tenuto da un processo vivo")
        assert 0 < clock.sleeps - before < 1000, "i giri non sono limitati dalla deadline"
        assert il.holder(lk)["pid"] == p.pid, "il lock del possessore vivo e' stato toccato"
        assert _thread_lock_is_free(lk)
    finally:
        p.kill()
        p.wait()


# ============================================================ mutation_guard con deadline assoluta
def test_q01_guard_with_a_future_deadline_works(lk, clock):
    with il.mutation_guard(lk, deadline=clock.now + 5):
        pass
    assert _second_process(GPROBE, lk) == "ACQUIRED"


def test_q01_guard_with_an_expired_deadline_is_refused_and_not_held(lk, clock):
    with pytest.raises(TimeoutError):
        with il.mutation_guard(lk, deadline=clock.now - 1):
            pytest.fail("guardia accettata con la deadline gia' scaduta")
    assert _second_process(GPROBE, lk) == "ACQUIRED"


def test_q01_guard_whose_thread_wait_consumed_the_deadline_never_attempts_the_os_lock(lk, clock, monkeypatch):
    key = str(Path(lk).with_name(Path(lk).name + ".guard").resolve())
    il._GUARD_THREADS[key] = _SlowLock(threading.Lock(), clock, 6.0)
    called = []
    monkeypatch.setattr(il, "_os_lock", lambda fd: called.append(fd))
    try:
        with pytest.raises(TimeoutError):
            with il.mutation_guard(lk, timeout=5.0, deadline=clock.now + 5.0):
                pytest.fail("guardia accettata dopo la scadenza")
    finally:
        il._GUARD_THREADS.pop(key, None)
    assert not called, "si e' tentato il lock del sistema operativo con la deadline gia' scaduta"


def test_q01_guard_obtained_after_the_deadline_is_released_and_the_body_does_not_run(lk, clock, monkeypatch):
    real = il._os_lock

    def late_lock(fd):
        real(fd)
        clock.now += 6                         # il lock del sistema operativo RIESCE, ma dopo la scadenza
    monkeypatch.setattr(il, "_os_lock", late_lock)
    ran = []
    with pytest.raises(TimeoutError):
        with il.mutation_guard(lk, timeout=5.0, deadline=clock.now + 5.0):
            ran.append(1)
    assert not ran
    monkeypatch.undo()
    assert _second_process(GPROBE, lk) == "ACQUIRED", "la guardia ottenuta in ritardo non e' stata rilasciata"
    assert _thread_lock_is_free(lk)


# ============================================================ remove_if_token / recover_if_dead dopo la scadenza
def _put(path, pid, ctime, token="T-EXT", kind="lock"):
    Path(path).write_text(json.dumps({"pid": pid, "pid_ctime": ctime, "token": token, "created_at": time.time(), "kind": kind}), encoding="utf-8")


def test_q01_remove_if_token_does_not_mutate_after_the_deadline(lk, clock):
    _put(lk, os.getpid(), il.self_identity()[1], token="OWNER")
    before = lk.read_bytes()
    assert il.remove_if_token(lk, "OWNER", deadline=clock.now - 0.5) is False          # token VALIDO, ma deadline scaduta: non si tocca nulla
    assert lk.read_bytes() == before
    assert il.remove_if_token(lk, "OWNER", deadline=clock.now + 5) is True              # contrasto
    assert not lk.exists()


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-I", "-c", "pass"])
    p.wait()
    return p.pid


def test_q01_recovery_does_not_remove_a_dead_lock_when_the_reaper_is_obtained_after_the_deadline(lk, clock, monkeypatch):
    _put(lk, _dead_pid(), 123.0, token="DEAD-OWNER")
    reap = lk.with_name(lk.name + ".reap")
    real_take = il.take_reaper

    def late_take(r, deadline=None):
        tok = real_take(r, deadline)
        clock.now += 6
        return tok
    monkeypatch.setattr(il, "take_reaper", late_take)
    removed = []
    real_remove = il.remove_if_token
    monkeypatch.setattr(il, "remove_if_token", lambda p, tok, **kw: (removed.append(str(p)), real_remove(p, tok, **kw))[1])
    assert il.recover_if_dead(lk, deadline=clock.now + 5) is False
    assert not [r for r in removed if not r.endswith(".reap")], "si e' TENTATA la rimozione del lock dopo la scadenza"
    assert lk.exists() and il.holder(lk)["token"] == "DEAD-OWNER", "il lock del possessore morto e' stato rimosso oltre la deadline"
    assert not reap.exists(), "il marcatore del recuperatore non e' stato rilasciato"
    monkeypatch.undo()
    assert il.recover_if_dead(lk, deadline=il.time.monotonic() + 5) is True               # contrasto: nei tempi, il recupero avviene
    assert not lk.exists()
