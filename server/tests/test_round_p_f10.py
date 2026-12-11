"""Round P F10 - chiusura dei blocchi indicati dalla revisione indipendente del Round O (M6, M10, deadline, recupero senza progresso).

  * M6: token vuoto o non stringa rifiutato SEMPRE (lock presente, assente, invalido, directory), non solo con il lock presente;
  * M10: la guardia del sistema operativo e' rilasciata davvero: un SECONDO PROCESSO la riacquisisce dopo l'uscita normale, dopo
    un'eccezione e dopo la contesa; la sequenza e' lock -> unlock esplicito -> chiusura dell'handle (spia), e si distinguono omissione
    dell'unlock, omissione della chiusura e guardia realmente trattenuta;
  * deadline UNICA: lock di thread, pubblicazione, recupero, guardia e cancellazione rispettano la stessa scadenza;
  * recupero senza progresso: una rimozione condizionale fallita NON produce piu' un retry immediato e non salta il controllo della
    deadline; nessun retry indefinito.
I test che potrebbero non terminare (regressione) girano in un SOTTOPROCESSO con tempo massimo: un blocco diventa un fallimento, non un
test sospeso. Nessun processo protetto viene toccato; tutto avviene in cartelle temporanee."""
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


def _put(path, pid, ctime, token="T-EXT", kind="lock"):
    Path(path).write_text(json.dumps({"pid": pid, "pid_ctime": ctime, "token": token, "created_at": time.time(), "kind": kind}), encoding="utf-8")


def _dead_pid():
    p = subprocess.Popen([sys.executable, "-I", "-c", "pass"])
    p.wait()
    return p.pid


@pytest.fixture
def lk(tmp_path):
    return tmp_path / "x.lock"


def _stub_only_for_the_lock(monkeypatch, fn):
    """Sostituisce remove_if_token SOLO per il lock: il marcatore del recuperatore (.reap) usa la funzione vera, cosi' il suo rilascio e' reale."""
    real = il.remove_if_token

    def wrapper(path, token, **kw):
        if str(path).endswith(".reap"):
            return real(path, token, **kw)
        return fn(path, token, **kw)
    monkeypatch.setattr(il, "remove_if_token", wrapper)


PROBE = textwrap.dedent('''
    import sys, time
    sys.path.insert(0, @SERVER@)
    from pathlib import Path
    from orchestrator_v1.core import identity_lock as il
    if @STARTED_FLAG@:
        Path(@STARTED@).write_text("1")
    t0 = time.monotonic()
    try:
        with il.mutation_guard(Path(@LOCK@), timeout=float(@TIMEOUT@)):
            print("ACQUIRED", round(time.monotonic() - t0, 3))
    except TimeoutError:
        print("BUSY", round(time.monotonic() - t0, 3))
''')


def _probe_src(lock, timeout, started=None):
    return (PROBE.replace("@SERVER@", repr(str(SERVER))).replace("@STARTED_FLAG@", repr(bool(started))).replace("@STARTED@", repr(str(started or "")))
            .replace("@LOCK@", repr(str(lock))).replace("@TIMEOUT@", repr(timeout)))


def _probe(lock, timeout=0.4, started=None):
    """Un SECONDO PROCESSO prova a prendere la guardia. Ritorna (ACQUIRED|BUSY, secondi)."""
    src = _probe_src(lock, timeout, started)
    r = subprocess.run([sys.executable, "-I", "-c", src], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    word, secs = r.stdout.split()
    return word, float(secs)


def _run_guarded(script: str, timeout=30):
    """Esegue `script` in un sottoprocesso con tempo massimo: un blocco e' un FALLIMENTO, non un test sospeso. Ritorna (stdout, secondi)."""
    t0 = time.monotonic()
    try:
        r = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        pytest.fail("il codice sotto prova non e' terminato entro %ds (attesa indefinita)" % timeout)
    assert r.returncode == 0, r.stderr[-800:]
    return r.stdout.strip(), time.monotonic() - t0


# ======================================================================== M6: semantica fail-closed del token
BAD_TOKENS = ["", None, 0, b"tok", ["tok"], True]


@pytest.mark.parametrize("bad", BAD_TOKENS)
def test_m6_empty_or_non_string_token_is_refused_with_a_valid_lock_present(lk, bad):
    _put(lk, os.getpid(), il.self_identity()[1], token="OWNER")
    before = lk.read_bytes()
    assert il.remove_if_token(lk, bad) is False
    assert lk.read_bytes() == before


@pytest.mark.parametrize("bad", BAD_TOKENS)
def test_m6_empty_or_non_string_token_is_refused_with_the_lock_ABSENT(lk, bad):
    """Il caso che il mutante M6 cambiava: con il lock assente un token vuoto otteneva True (successo). Deve restare False."""
    assert not lk.exists()
    assert il.remove_if_token(lk, bad) is False
    assert not lk.exists()


def test_m6_a_valid_token_on_an_absent_lock_is_still_success(lk):
    assert il.remove_if_token(lk, "QUALSIASI-VALIDO") is True       # contrasto: l'assenza vale successo solo con un token valido


@pytest.mark.parametrize("kind", ["invalid_text", "empty_file", "directory"])
def test_m6_empty_token_is_refused_on_a_lock_without_valid_identity(lk, kind):
    if kind == "invalid_text":
        lk.write_text("non e' json")
    elif kind == "empty_file":
        lk.write_text("")
    else:
        lk.mkdir()
    assert il.remove_if_token(lk, "") is False
    assert lk.exists()


def test_m6_reaper_marker_is_not_released_with_an_empty_token(lk):
    reap = lk.with_name(lk.name + ".reap")
    tok = il.take_reaper(reap)
    assert tok
    il.release_reaper(reap, "")
    assert reap.exists() and il.holder(reap)["token"] == tok
    il.release_reaper(reap, tok)
    assert not reap.exists()


# ======================================================================== M10: guardia realmente rilasciata (secondo processo)
def test_m10_guard_is_held_while_inside_and_released_after_normal_exit_by_a_second_process(lk):
    with il.mutation_guard(lk):
        word, _ = _probe(lk, timeout=0.3)
        assert word == "BUSY", "un secondo processo ha preso la guardia mentre era trattenuta"
    word, _ = _probe(lk, timeout=5)
    assert word == "ACQUIRED", "la guardia non e' stata rilasciata all'uscita (guardia realmente trattenuta)"


class _Boom(BaseException):
    pass


@pytest.mark.parametrize("exc", [ValueError("x"), _Boom()])
def test_m10_guard_is_released_after_an_exception_inside_the_section(lk, exc):
    with pytest.raises(type(exc)):
        with il.mutation_guard(lk):
            assert _probe(lk, timeout=0.2)[0] == "BUSY"
            raise exc
    assert _probe(lk, timeout=5)[0] == "ACQUIRED"


def test_m10_second_process_waiting_under_contention_gets_it_after_the_release(lk, tmp_path):
    started = tmp_path / "started"
    src = _probe_src(lk, 20, started)
    with il.mutation_guard(lk):
        child = subprocess.Popen([sys.executable, "-I", "-c", src], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            t0 = time.time()
            while not started.exists() and time.time() - t0 < 60:
                time.sleep(0.02)
            assert started.exists()
            time.sleep(0.6)                                  # il figlio sta aspettando la guardia
            assert child.poll() is None
        except BaseException:
            child.kill(); child.wait()
            raise
    out, err = child.communicate(timeout=60)
    word, secs = out.split()
    secs = float(secs)
    assert word == "ACQUIRED", err
    assert secs >= 0.4, "il figlio non ha atteso la guardia (non era trattenuta davvero)"


def test_m10_guard_timeout_in_the_same_process_releases_the_thread_lock(lk, tmp_path):
    started, release = tmp_path / "s", tmp_path / "r"
    holder_src = textwrap.dedent('''
        import sys, time
        sys.path.insert(0, %r)
        from pathlib import Path
        from orchestrator_v1.core import identity_lock as il
        with il.mutation_guard(Path(%r)):
            Path(%r).write_text("1")
            while not Path(%r).exists():
                time.sleep(0.02)
    ''' % (str(SERVER), str(lk), str(started), str(release)))
    h = subprocess.Popen([sys.executable, "-I", "-c", holder_src])
    try:
        t0 = time.time()
        while not started.exists() and time.time() - t0 < 60:
            time.sleep(0.02)
        with pytest.raises(TimeoutError):
            with il.mutation_guard(lk, timeout=0.2):
                pass
    finally:
        release.write_text("1")
        h.wait(timeout=60)
    with il.mutation_guard(lk, timeout=5):                  # il lock di thread non e' rimasto preso dal timeout precedente
        pass


class _Spy:
    """Registra la sequenza lock -> unlock -> close sul descrittore della guardia."""

    def __init__(self, monkeypatch):
        self.events = []
        self.fd = None
        real_lock, real_unlock, real_close = il._os_lock, il._os_unlock, os.close

        def lock(fd):
            self.fd = fd
            self.events.append("lock")
            return real_lock(fd)

        def unlock(fd):
            self.events.append("unlock" if fd == self.fd else "unlock-other")
            return real_unlock(fd)

        def close(fd):
            if fd == self.fd:
                self.events.append("close")
            return real_close(fd)

        monkeypatch.setattr(il, "_os_lock", lock)
        monkeypatch.setattr(il, "_os_unlock", unlock)
        monkeypatch.setattr(os, "close", close)


def test_m10_sequence_is_lock_then_explicit_unlock_then_handle_close(lk, monkeypatch):
    """Contratto: l'unlock ESPLICITO e la chiusura dell'handle sono due passi distinti e in questo ordine. Omettere l'unlock lascia il rilascio
    alla sola chiusura (stesso esito osservabile): questo test lo rende rilevabile invece di dichiararlo equivalente."""
    spy = _Spy(monkeypatch)
    with il.mutation_guard(lk):
        pass
    assert spy.events == ["lock", "unlock", "close"], spy.events
    with pytest.raises(ValueError):
        with il.mutation_guard(lk):
            raise ValueError("x")
    assert spy.events == ["lock", "unlock", "close", "lock", "unlock", "close"], spy.events


def test_m10_handle_is_really_closed_after_the_section(lk, monkeypatch):
    spy = _Spy(monkeypatch)
    with il.mutation_guard(lk):
        pass
    with pytest.raises(OSError):
        os.fstat(spy.fd)                                     # descrittore chiuso, non perso


def test_m10_explicit_unlock_alone_releases_the_guard_even_if_the_handle_stays_open(lk, monkeypatch):
    """Distingue l'unlock esplicito dalla chiusura dell'handle: con la chiusura resa inefficace (handle perso) un secondo processo
    riacquisisce la guardia SOLO grazie all'unlock esplicito."""
    leaked = []
    real_close = os.close
    monkeypatch.setattr(os, "close", lambda fd: leaked.append(fd))
    try:
        with il.mutation_guard(lk):
            pass
        word, _ = _probe(lk, timeout=5)
        assert word == "ACQUIRED"
    finally:
        monkeypatch.undo()
        for fd in leaked:
            try:
                real_close(fd)
            except OSError:
                pass


def test_m10_handle_close_alone_also_releases_the_guard_documenting_the_externally_equal_effect(lk, monkeypatch):
    """Senza l'unlock esplicito, la sola chiusura dell'handle rilascia comunque la guardia: l'esito osservabile da un altro processo e'
    uguale. E' per questo che l'ordine e' asserito dalla spia e non solo dal secondo processo."""
    monkeypatch.setattr(il, "_os_unlock", lambda fd: None)
    with il.mutation_guard(lk):
        pass
    monkeypatch.undo()
    assert _probe(lk, timeout=5)[0] == "ACQUIRED"


def test_m10_guard_really_retained_when_neither_unlock_nor_close_happen_is_detected(lk, monkeypatch):
    """Una guardia realmente trattenuta (ne' unlock ne' close) e' visibile da un secondo processo: BUSY. Prova che il rilevatore funziona."""
    leaked = []
    real_close = os.close
    monkeypatch.setattr(il, "_os_unlock", lambda fd: None)
    monkeypatch.setattr(os, "close", lambda fd: leaked.append(fd))
    try:
        with il.mutation_guard(lk):
            pass
        assert _probe(lk, timeout=0.3)[0] == "BUSY"
    finally:
        monkeypatch.undo()
        for fd in leaked:
            try:
                real_close(fd)
            except OSError:
                pass
    assert _probe(lk, timeout=5)[0] == "ACQUIRED"


# ======================================================================== deadline UNICA
def test_deadline_remove_if_token_does_not_wait_the_default_guard_timeout(lk, tmp_path):
    """Con la guardia tenuta da un altro processo e una deadline scaduta, la rimozione ritorna subito (non dopo i 5 s di default)."""
    started, release = tmp_path / "s", tmp_path / "r"
    holder_src = textwrap.dedent('''
        import sys, time
        sys.path.insert(0, %r)
        from pathlib import Path
        from orchestrator_v1.core import identity_lock as il
        with il.mutation_guard(Path(%r)):
            Path(%r).write_text("1")
            while not Path(%r).exists():
                time.sleep(0.02)
    ''' % (str(SERVER), str(lk), str(started), str(release)))
    _put(lk, os.getpid(), il.self_identity()[1], token="OWNER")
    h = subprocess.Popen([sys.executable, "-I", "-c", holder_src])
    try:
        t0 = time.time()
        while not started.exists() and time.time() - t0 < 60:
            time.sleep(0.02)
        t = time.monotonic()
        assert il.remove_if_token(lk, "OWNER", deadline=time.monotonic() + 0.2) is False
        assert time.monotonic() - t < 1.5, "la rimozione ha atteso oltre la deadline"
        assert json.loads(lk.read_text())["token"] == "OWNER"
    finally:
        release.write_text("1")
        h.wait(timeout=60)


@pytest.mark.skipif(not IS_NT, reason="un file aperto senza condivisione di cancellazione e' un caso Windows")
def test_deadline_unlink_retry_stops_at_the_deadline_when_the_file_is_held_open(lk, tmp_path):
    started, release = tmp_path / "s", tmp_path / "r"
    lk.write_text("x")
    holder_src = textwrap.dedent('''
        import time
        from pathlib import Path
        fh = open(%r, "r+b")
        Path(%r).write_text("1")
        while not Path(%r).exists():
            time.sleep(0.02)
    ''' % (str(lk), str(started), str(release)))
    h = subprocess.Popen([sys.executable, "-I", "-c", holder_src])
    try:
        t0 = time.time()
        while not started.exists() and time.time() - t0 < 60:
            time.sleep(0.02)
        t = time.monotonic()
        assert il.unlink_retry(lk, deadline=time.monotonic() + 0.15) is False
        assert time.monotonic() - t < 0.8
        t = time.monotonic()
        assert il.unlink_retry(lk, deadline=time.monotonic() - 1) is False        # deadline gia' scaduta: un solo tentativo
        assert time.monotonic() - t < 0.3
    finally:
        release.write_text("1")
        h.wait(timeout=60)


@pytest.mark.skipif(not IS_NT, reason="un file aperto senza condivisione di cancellazione e' un caso Windows")
def test_deadline_is_passed_down_to_the_unlink_inside_remove_if_token(lk, tmp_path):
    """Sopravvissuto del primo giro di mutanti (P-D9): con il lock del titolare tenuto aperto da un altro processo la cancellazione fallisce
    davvero; remove_if_token deve fermarsi alla SUA deadline (~0,15 s), non dopo i ~1 s dei 200 tentativi di default."""
    started, release = tmp_path / "s", tmp_path / "r"
    _put(lk, os.getpid(), il.self_identity()[1], token="OWNER")
    holder_src = textwrap.dedent('''
        import time
        from pathlib import Path
        fh = open(%r, "r+b")
        Path(%r).write_text("1")
        while not Path(%r).exists():
            time.sleep(0.02)
    ''' % (str(lk), str(started), str(release)))
    h = subprocess.Popen([sys.executable, "-I", "-c", holder_src])
    try:
        t0 = time.time()
        while not started.exists() and time.time() - t0 < 60:
            time.sleep(0.02)
        t = time.monotonic()
        assert il.remove_if_token(lk, "OWNER", deadline=time.monotonic() + 0.15) is False
        assert time.monotonic() - t < 0.7, "la cancellazione non ha rispettato la deadline di remove_if_token"
    finally:
        release.write_text("1")
        h.wait(timeout=60)


def test_recover_returns_false_when_the_lock_loses_its_identity_between_the_first_check_and_the_marker(lk, monkeypatch):
    """Sopravvissuto del primo giro di mutanti (P-D7): il file diventa privo di identita' DOPO la prima lettura e PRIMA della rilettura sotto
    il marcatore del recuperatore: nessun progresso (si aspetta), e il marcatore viene comunque rilasciato."""
    _put(lk, _dead_pid(), None, token="T-ORFANO")
    real_take = il.take_reaper

    def take_then_corrupt(reap, deadline=None):
        tok = real_take(reap, deadline)
        lk.write_text("corrotto dopo la prima lettura")
        return tok
    monkeypatch.setattr(il, "take_reaper", take_then_corrupt)
    assert il.recover_if_dead(lk) is False
    assert lk.read_text() == "corrotto dopo la prima lettura"
    assert not lk.with_name(lk.name + ".reap").exists()


def test_deadline_thread_lock_wait_is_bounded(lk):
    """Prima il lock di thread si prendeva senza limite: un altro thread del processo che lo tiene faceva attendere per sempre."""
    held, go = threading.Event(), threading.Event()

    def holder():
        with il.IdentityLock(lk, timeout=5):
            held.set()
            go.wait(30)

    t = threading.Thread(target=holder, daemon=True)
    t.start()
    assert held.wait(10)
    res = {}

    def waiter():
        t0 = time.monotonic()
        try:
            with il.IdentityLock(lk, timeout=0.3):
                res["r"] = "ACQUIRED"
        except TimeoutError:
            res["r"] = "TIMEOUT"
        res["s"] = time.monotonic() - t0

    w = threading.Thread(target=waiter, daemon=True)
    w.start()
    w.join(10)
    go.set(); t.join(10)
    assert not w.is_alive(), "l'acquisizione non e' terminata (attesa indefinita sul lock di thread)"
    assert res["r"] == "TIMEOUT" and res["s"] < 1.5, res


def _bounded(fn, limit=15):
    """Esegue `fn` in un thread demone: se non termina entro `limit` secondi e' un FALLIMENTO (attesa indefinita), non un test sospeso."""
    res = {}

    def run():
        try:
            res["v"] = fn()
        except BaseException as exc:      # noqa: BLE001 - si rilancia nel thread del test
            res["e"] = exc
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(limit)
    if t.is_alive():
        pytest.fail("l'operazione non e' terminata entro %ds (attesa indefinita)" % limit)
    if "e" in res:
        raise res["e"]
    return res.get("v")


def test_deadline_live_foreign_owner_times_out_within_the_deadline(lk):
    sleeper = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)"])
    time.sleep(0.4)
    try:
        _put(lk, sleeper.pid, rl._pid_ctime(sleeper.pid), token="VIVO")

        def attempt():
            t0 = time.monotonic()
            try:
                with il.IdentityLock(lk, timeout=0.5):
                    return "ACQUIRED", time.monotonic() - t0
            except TimeoutError:
                return "TIMEOUT", time.monotonic() - t0
        outcome, secs = _bounded(attempt)
        assert outcome == "TIMEOUT" and secs < 1.8, (outcome, secs)
        assert json.loads(lk.read_text())["token"] == "VIVO"
    finally:
        sleeper.kill(); sleeper.wait()


def test_deadline_applies_to_the_removal_of_a_dead_recoverers_marker(lk, tmp_path):
    """Il percorso di recupero ha un secondo punto di attesa: la rimozione del marcatore di un recuperatore MORTO prende la guardia del
    marcatore. Con quella guardia trattenuta da un altro processo l'acquisizione deve fermarsi alla deadline, non dopo i 5 s di default."""
    reap = lk.with_name(lk.name + ".reap")
    _put(lk, _dead_pid(), None, token="T-ORFANO")
    _put(reap, _dead_pid(), None, token="T-RECUPERATORE-MORTO", kind="reaper")
    started, release = tmp_path / "s", tmp_path / "r"
    holder_src = textwrap.dedent('''
        import sys, time
        sys.path.insert(0, %r)
        from pathlib import Path
        from orchestrator_v1.core import identity_lock as il
        with il.mutation_guard(Path(%r)):
            Path(%r).write_text("1")
            while not Path(%r).exists():
                time.sleep(0.02)
    ''' % (str(SERVER), str(reap), str(started), str(release)))
    h = subprocess.Popen([sys.executable, "-I", "-c", holder_src])
    try:
        t0 = time.time()
        while not started.exists() and time.time() - t0 < 60:
            time.sleep(0.02)
        src = textwrap.dedent('''
            import json, sys, time
            sys.path.insert(0, %r)
            from pathlib import Path
            from orchestrator_v1.core import identity_lock as il
            t0 = time.monotonic()
            try:
                with il.IdentityLock(Path(%r), timeout=0.5):
                    o = "ACQUIRED"
            except TimeoutError:
                o = "TIMEOUT"
            print(json.dumps({"o": o, "s": time.monotonic() - t0}))
        ''' % (str(SERVER), str(lk)))
        out, _ = _run_guarded(src, timeout=60)
        r = json.loads(out)
        assert r["o"] == "TIMEOUT" and r["s"] < 0.5 + 1.5, r
    finally:
        release.write_text("1")
        h.wait(timeout=60)


_NO_PROGRESS = textwrap.dedent('''
    import json, os, subprocess, sys, time
    sys.path.insert(0, %r)
    from pathlib import Path
    from orchestrator_v1.core import identity_lock as il
    lk = Path(%r)
    p = subprocess.Popen([sys.executable, "-I", "-c", "pass"]); p.wait()
    lk.write_text(json.dumps({"pid": p.pid, "pid_ctime": None, "token": "T-ORFANO", "created_at": time.time(), "kind": "lock"}))
    calls = {"remove": 0, "recover": 0}
    real_recover = il.recover_if_dead
    def stub_remove(path, token, **kw):
        calls["remove"] += 1
        return False                                   # rimozione condizionale FALLITA, il lock resta
    def counting_recover(path, **kw):
        calls["recover"] += 1
        return real_recover(path, **kw)
    il.remove_if_token = stub_remove
    il.recover_if_dead = counting_recover
    t0 = time.monotonic()
    try:
        with il.IdentityLock(lk, timeout=%r):
            outcome = "ACQUIRED"
    except TimeoutError:
        outcome = "TIMEOUT"
    print(json.dumps({"outcome": outcome, "secs": time.monotonic() - t0, "calls": calls, "token": json.loads(lk.read_text())["token"]}))
''')


def test_no_progress_recovery_with_failed_conditional_removal_respects_the_deadline_and_does_not_spin(lk):
    """Il difetto indicato da VEGETA: con possessore DEAD e rimozione condizionale fallita, recover_if_dead restituiva True (retry
    immediato) e il ramo saltava la deadline. Ora: nessun progresso -> si aspetta, la deadline vale, i tentativi sono limitati."""
    out, _ = _run_guarded(_NO_PROGRESS % (str(SERVER), str(lk), 0.6), timeout=30)
    r = json.loads(out)
    assert r["outcome"] == "TIMEOUT", r
    assert r["secs"] < 0.6 + 1.2, r
    assert r["token"] == "T-ORFANO"
    assert 1 <= r["calls"]["recover"] <= 400, r          # limitati dall'attesa fra i giri, non un ciclo senza pausa


def test_recover_returns_false_when_the_conditional_removal_failed_and_nothing_changed(lk, monkeypatch):
    _put(lk, _dead_pid(), None, token="T-ORFANO")
    _stub_only_for_the_lock(monkeypatch, lambda path, token, **kw: False)
    assert il.recover_if_dead(lk) is False
    assert json.loads(lk.read_text())["token"] == "T-ORFANO"
    assert not lk.with_name(lk.name + ".reap").exists()


def test_recover_returns_true_only_on_real_progress_when_the_lock_changed_during_a_failed_removal(lk, monkeypatch):
    _put(lk, _dead_pid(), None, token="T-ORFANO")

    def other_owner_took_over(path, token, **kw):
        _put(lk, os.getpid(), il.self_identity()[1], token="T-NUOVO")        # un altro possessore valido nel frattempo
        return False
    _stub_only_for_the_lock(monkeypatch, other_owner_took_over)
    assert il.recover_if_dead(lk) is True
    assert json.loads(lk.read_text())["token"] == "T-NUOVO"


def test_recover_returns_false_when_the_lock_becomes_an_invalid_file_during_removal(lk, monkeypatch):
    _put(lk, _dead_pid(), None, token="T-ORFANO")

    def becomes_garbage(path, token, **kw):
        lk.write_text("corrotto")
        return False
    _stub_only_for_the_lock(monkeypatch, becomes_garbage)
    assert il.recover_if_dead(lk) is False


@pytest.mark.skipif(not IS_NT, reason="un file aperto senza condivisione di cancellazione e' un caso Windows")
def test_real_dead_owner_lock_that_cannot_be_deleted_times_out_instead_of_retrying_forever(lk, tmp_path):
    """Caso reale (non simulato): il lock di un possessore morto e' tenuto aperto da un altro processo, quindi la cancellazione fallisce
    davvero. L'acquisizione deve fermarsi alla deadline."""
    started, release = tmp_path / "s", tmp_path / "r"
    dead = _dead_pid()
    lk.write_text(json.dumps({"pid": dead, "pid_ctime": None, "token": "T-ORFANO", "created_at": time.time(), "kind": "lock"}))
    holder_src = textwrap.dedent('''
        import time
        from pathlib import Path
        fh = open(%r, "r+b")
        Path(%r).write_text("1")
        while not Path(%r).exists():
            time.sleep(0.02)
    ''' % (str(lk), str(started), str(release)))
    h = subprocess.Popen([sys.executable, "-I", "-c", holder_src])
    try:
        t0 = time.time()
        while not started.exists() and time.time() - t0 < 60:
            time.sleep(0.02)
        src = textwrap.dedent('''
            import json, sys, time
            sys.path.insert(0, %r)
            from pathlib import Path
            from orchestrator_v1.core import identity_lock as il
            t0 = time.monotonic()
            try:
                with il.IdentityLock(Path(%r), timeout=0.8):
                    o = "ACQUIRED"
            except TimeoutError:
                o = "TIMEOUT"
            print(json.dumps({"o": o, "s": time.monotonic() - t0}))
        ''' % (str(SERVER), str(lk)))
        out, _ = _run_guarded(src, timeout=40)
        r = json.loads(out)
        assert r["o"] == "TIMEOUT" and r["s"] < 0.8 + 0.7, r
    finally:
        release.write_text("1")
        h.wait(timeout=60)
