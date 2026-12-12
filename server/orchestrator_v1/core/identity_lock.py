"""identity_lock.py - lock su file legato all'IDENTITA' del possessore (Round N F10).

Perche' esiste: la telemetria Trading (`trading_v1/supervisor.py`) e il registro dei consumi dell'Analyst (`agents/analyst_grants.py`)
avevano ciascuno la propria copia di una logica di lock con tre difetti, rilevati dalla revisione indipendente del Round M:

  1. il recuperatore (`.reap`) si poteva rubare per ANZIANITA' (5 s): un recuperatore vivo ma in pausa perdeva il marcatore;
  2. un errore di interrogazione del processo (OpenProcess negato) valeva "processo morto": una vitalita' IGNOTA autorizzava
     una nuova acquisizione;
  3. il lockfile nasceva vuoto e l'identita' veniva scritta dopo: c'era una finestra senza identita' completa.

Regole di questo modulo (nessun recupero per sola eta', mai):
  * la vitalita' e' a TRE stati: ALIVE, DEAD, UNKNOWN. Si recupera SOLO su DEAD (processo inesistente, oppure PID riusato con un
    altro istante di creazione). ALIVE e UNKNOWN non autorizzano mai un'acquisizione ne' un recupero;
  * il lockfile e il marcatore del recuperatore vengono PUBBLICATI con identita' completa (pid, creazione del processo, token) tramite
    un temporaneo e `os.link` (atomico: esiste gia' completo oppure non esiste);
  * un lockfile esistente senza identita' valida (vuoto, corrotto, formato storico, directory) e' UNKNOWN: non si rimuove da solo;
    serve l'intervento dell'operatore (fail-closed, documentato);
  * il recuperatore e' identificato: un solo recuperatore alla volta, il suo marcatore si recupera solo se il suo processo e' DEAD,
    prima di agire riverifica di essere ancora il titolare del marcatore (copre pause di qualunque durata) e il lock viene tolto con
    rinomina atomica + verifica del token (se non e' quello esaminato viene rimesso a posto);
  * il rilascio cancella SOLO il lock con il proprio token, e lo fa con verifica e rimozione nella STESSA sezione protetta da un lock del
    sistema operativo (Round O F10): il file non viene piu' spostato prima di aver confermato il token.

Riuso: l'istante di creazione del processo e' `orchestrator_v1.core.resource_lease._pid_ctime` (meccanismo esistente). Il tri-stato e'
qui perche' `resource_lease._pid_alive` restituisce False anche su accesso negato (F-RL-27, di competenza della riconciliazione con
Cursor: questo modulo NON modifica `resource_lease.py`).

Limiti dichiarati: richiede un filesystem con collegamenti fisici (NTFS, ext4...: su FAT/exFAT `os.link` fallisce e l'acquisizione fallisce
in modo esplicito); il recupero del marcatore di un recuperatore morto e' un confronto-poi-rinomina (finestra di microsecondi se due
recuperatori distinti lo giudicano morto contemporaneamente); processi in sandbox con accesso negato risultano UNKNOWN.
"""
from __future__ import annotations

import contextlib
import ctypes
import json
import os
import threading
import time
import uuid
from pathlib import Path

from orchestrator_v1.core import resource_lease as _rl

ALIVE, DEAD, UNKNOWN = "ALIVE", "DEAD", "UNKNOWN"
ABSENT, INVALID, VALID = "ABSENT", "INVALID", "VALID"
LOCK_TIMEOUT_S = 10.0

_THREAD_LOCKS: dict = {}
_THREAD_LOCKS_GUARD = threading.Lock()
_SELF = {"pid": None, "ctime": None}
_HELD: set = set()       # lock che QUESTO processo sta tenendo ora dentro una sezione critica (protetto dal lock di thread per percorso)
_REAPING: set = set()    # marcatori di recupero che QUESTO processo sta tenendo ora


def thread_lock(path: Path):
    """I thread dello stesso processo si serializzano prima del lockfile: un lock con il PID di questo processo che nessun thread
    sta tenendo e' davvero un residuo, non il lock di un altro thread appena acquisito."""
    key = str(Path(path).resolve())
    with _THREAD_LOCKS_GUARD:
        return _THREAD_LOCKS.setdefault(key, threading.RLock())


def _expired(deadline) -> bool:
    """Round Q F10: la deadline MONOTONICA e' arrivata (>=). None = nessuna deadline. Un'acquisizione che COMPLETA quando e' scaduta e' un fallimento."""
    return deadline is not None and time.monotonic() >= deadline


def _remaining(deadline) -> float | None:
    """Secondi che restano alla deadline MONOTONICA (None = nessuna deadline). Mai negativo."""
    return None if deadline is None else max(0.0, deadline - time.monotonic())


def unlink_retry(path: Path, deadline: float | None = None) -> bool:
    """Windows: un lettore con il file aperto (senza FILE_SHARE_DELETE) fa fallire la cancellazione per qualche millisecondo.
    Round P F10: con una `deadline` i tentativi si fermano alla scadenza (prima erano sempre fino a 200, ~1 s oltre la deadline)."""
    for _ in range(200):
        try:
            Path(path).unlink()
            return True
        except FileNotFoundError:
            return True
        except PermissionError:
            if deadline is not None and time.monotonic() >= deadline:
                return False
            time.sleep(0.005)
        except OSError:
            return False
    return False


def self_identity():
    """(pid, creazione del processo), calcolati una volta per processo (e ricalcolati dopo un fork)."""
    pid = os.getpid()
    if _SELF["pid"] != pid:
        _SELF["pid"], _SELF["ctime"] = pid, _rl._pid_ctime(pid)
    return pid, _SELF["ctime"]


def _is_int(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def process_state(pid) -> str:
    """ALIVE / DEAD / UNKNOWN. UNKNOWN = non si riesce a stabilire (accesso negato, errore): MAI trattato come morto."""
    if not _is_int(pid) or pid <= 0:
        return UNKNOWN
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return DEAD
        except PermissionError:
            return ALIVE          # il processo esiste, solo non e' nostro
        except OSError:
            return UNKNOWN
        return ALIVE
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.OpenProcess.restype = wintypes.HANDLE
    k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k.GetExitCodeProcess.restype = wintypes.BOOL
    k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    k.GetProcessTimes.restype = wintypes.BOOL
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = k.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        err = ctypes.get_last_error()
        return DEAD if err == 87 else UNKNOWN            # 87 = ERROR_INVALID_PARAMETER (nessun processo); 5 = accesso negato -> ignoto
    try:
        code = wintypes.DWORD()
        if not k.GetExitCodeProcess(handle, ctypes.byref(code)):
            return UNKNOWN
        if code.value != 259:                            # 259 = STILL_ACTIVE
            return DEAD
        created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))   # un processo puo' terminare con codice 259
        if not k.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user)):
            return UNKNOWN
        return DEAD if (exited.dwHighDateTime or exited.dwLowDateTime) else ALIVE
    finally:
        k.CloseHandle(handle)


def owner_state(held: dict):
    """(stato, motivo) del possessore descritto da {pid, pid_ctime}. DEAD solo se il processo non esiste o il PID e' stato riusato."""
    state = process_state(held.get("pid"))
    if state != ALIVE:
        return state, "PROCESS_" + state
    recorded = held.get("pid_ctime")
    if _is_int(recorded):
        actual = _rl._pid_ctime(held["pid"])
        if actual is None:
            return UNKNOWN, "CREATION_TIME_UNREADABLE"
        if actual != recorded:
            return DEAD, "PID_REUSED_CREATION_TIME_MISMATCH"
    return ALIVE, None


def holder_status(path: Path):
    """(ABSENT|INVALID|VALID, dati). INVALID = esiste ma senza identita' valida (vuoto, corrotto, directory, formato storico)."""
    p = Path(path)
    try:
        raw = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ABSENT, None
    except (OSError, ValueError):
        return INVALID, None
    try:
        data = json.loads(raw)
    except ValueError:
        return INVALID, None
    if isinstance(data, dict) and _is_int(data.get("pid")) and data["pid"] > 0 and isinstance(data.get("token"), str) and data["token"]:
        return VALID, data
    return INVALID, None


def holder(path: Path):
    st, data = holder_status(path)
    return data if st == VALID else None


def publish(path: Path, payload: dict) -> bool:
    """Crea `path` GIA' COMPLETO di identita': scrive un temporaneo unico e lo collega con `os.link` (atomico: il file nuovo non esiste mai
    vuoto o a meta'). False se `path` esiste; un errore diverso (es. filesystem senza collegamenti fisici) si propaga: nessun ripiego."""
    p = Path(path)
    tmp = p.with_name("%s.%d.%s.tmp" % (p.name, os.getpid(), uuid.uuid4().hex[:10]))
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)
    try:
        os.link(tmp, p)
        return True
    except (FileExistsError, PermissionError):        # Windows: PermissionError mentre il file e' in cancellazione
        return False
    finally:
        unlink_retry(tmp)


GUARD_TIMEOUT_S = 5.0
CLEANUP_TIMEOUT_S = 2.0         # Round R F10: limite SEPARATO e dichiarato del rilascio di un'acquisizione tardiva (non il residuo della deadline originale)
_GUARD_THREADS: dict = {}
_LATE_LEFTOVERS: dict = {}      # percorso -> token del NOSTRO residuo lasciato da un rilascio tardivo fallito (osservabile: `late_leftovers()`)


def _os_lock(fd: int) -> None:
    """Lock esclusivo NON bloccante sul primo byte del file di guardia. OSError se e' tenuto da un altro processo/handle."""
    if os.name == "nt":
        import msvcrt
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _os_unlock(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass          # la chiusura del descrittore rilascia comunque il lock del sistema operativo


@contextlib.contextmanager
def mutation_guard(path: Path, timeout: float = GUARD_TIMEOUT_S, deadline: float | None = None):
    """Sezione protetta da un lock del SISTEMA OPERATIVO sul file `<path>.guard` (Round O F10). Dentro la sezione la verifica del
    possessore e la modifica del lock sono UN'unica operazione: nessun altro che usi questo modulo puo' cambiare il file fra le due.
    Il lock del sistema operativo si libera da solo se il processo muore (nessun residuo da recuperare, nessuna soglia di eta') e
    non e' mai il lock logico: serve solo a rendere atomico il controllo-poi-modifica. TimeoutError se non si ottiene.
    Round Q F10: con una `deadline` assoluta (monotonica) la guardia ottenuta DOPO la scadenza non vale: si rilascia e si solleva TimeoutError
    (il primo tentativo riuscito non e' piu' esente dal controllo)."""
    if deadline is not None:
        timeout = min(timeout, _remaining(deadline))
    gp = Path(path)
    gp = gp.with_name(gp.name + ".guard")
    key = str(gp.resolve())
    with _THREAD_LOCKS_GUARD:
        tl = _GUARD_THREADS.setdefault(key, threading.Lock())
    if not tl.acquire(timeout=timeout):
        raise TimeoutError("mutation guard busy (threads): %s" % gp.name)
    fd = None
    try:
        if _expired(deadline):
            raise TimeoutError("mutation guard: deadline expired while waiting (threads): %s" % gp.name)
        fd = os.open(str(gp), os.O_RDWR | os.O_CREAT, 0o600)
        end = time.monotonic() + timeout
        while True:
            try:
                _os_lock(fd)
                break
            except OSError:
                if time.monotonic() > end:
                    raise TimeoutError("mutation guard busy (processes): %s" % gp.name)
                time.sleep(0.002)
        try:
            if _expired(deadline):
                raise TimeoutError("mutation guard: deadline expired after the lock was obtained: %s" % gp.name)
            yield
        finally:
            _os_unlock(fd)
    finally:
        if fd is not None:
            os.close(fd)
        tl.release()


def remove_if_token(path: Path, token: str, *, timeout: float = GUARD_TIMEOUT_S, deadline: float | None = None) -> bool:
    """Toglie `path` SOLO se porta `token`, con verifica e rimozione nella STESSA sezione protetta (Round O F10). Il file non viene mai
    spostato, rinominato ne' alterato prima di aver confermato il token: un chiamante con un token diverso lascia il lock intatto e
    non apre alcuna finestra in cui il lock di un altro possessore risulti assente. True se alla fine il lock non c'e' piu' (o non c'era);
    False se appartiene ad altri, se non ha identita' valida, o se la sezione protetta non si ottiene (fail-closed: non si tocca nulla).
    Round P F10 - SEMANTICA FAIL-CLOSED DEL TOKEN: un token vuoto o non stringa e' rifiutato (False) SEMPRE, anche con il lock assente:
    «lock assente» vale True solo per un token valido (un chiamante senza token non puo' ottenere un esito di successo da questa funzione).
    `deadline` (monotonica) e' l'unica scadenza valida: limita sia l'attesa della guardia sia i tentativi di cancellazione."""
    p = Path(path)
    if not isinstance(token, str) or not token:
        return False
    try:
        with mutation_guard(p, timeout, deadline=deadline):
            status, held = holder_status(p)
            if status == ABSENT:
                return True
            if status != VALID or held["token"] != token:
                return False
            return unlink_retry(p, deadline)
    except TimeoutError:
        return False


def _identity_payload(kind: str, token: str) -> dict:
    pid, ctime = self_identity()
    return {"pid": pid, "pid_ctime": ctime, "token": token, "created_at": time.time(), "kind": kind}


def _own_leftover(path: Path, held: dict, registry: set) -> bool:
    """Residuo di una NOSTRA sezione gia' conclusa (cancellazione fallita): stesso PID, ma questo processo non lo sta tenendo.
    Sicuro perche' il lock di thread per percorso e' in mano a chi sta acquisendo."""
    return held["pid"] == os.getpid() and str(path) not in registry


def take_reaper(reap: Path, deadline: float | None = None):
    """Un solo recuperatore alla volta. Ritorna il token del marcatore preso, oppure None. Il marcatore di un recuperatore ALIVE o UNKNOWN
    (anche se vecchio di ore: una pausa non e' una morte) non si prende; quello di un recuperatore DEAD si toglie con verifica del token."""
    token = uuid.uuid4().hex
    for _ in range(3):
        if publish(reap, _identity_payload("reaper", token)):
            _REAPING.add(str(reap))
            return token
        st, held = holder_status(reap)
        if st == ABSENT:
            continue
        if st == INVALID:
            return None
        state, _why = owner_state(held)
        if state == ALIVE and _own_leftover(reap, held, _REAPING):
            state = DEAD
        if state != DEAD or not remove_if_token(reap, held["token"], deadline=deadline):
            return None
        if deadline is not None and time.monotonic() >= deadline:
            return None
    return None


def release_reaper(reap: Path, token: str) -> None:
    _REAPING.discard(str(reap))
    remove_if_token(reap, token)          # Round O F10: verifica del token e rimozione nella stessa sezione protetta


def _progressed(lock: Path, seen: str) -> bool:
    """Il lock esaminato (`seen`) non c'e' piu' o e' stato sostituito da un altro possessore valido: il sistema e' avanzato."""
    st, now = holder_status(lock)
    return st == ABSENT or (st == VALID and now["token"] != seen)


def recover_if_dead(lock_path: Path, *, deadline: float | None = None) -> bool:
    """True SOLO se c'e' stato PROGRESSO (il lockfile e' sparito, e' stato rimosso o e' passato a un altro possessore valido): il chiamante
    puo' riprovare subito. False se non c'e' progresso (possessore vivo o ignoto, marcatore non ottenuto, rimozione condizionale fallita,
    file senza identita' valida): il chiamante ASPETTA e ricontrolla la deadline. Round P F10: prima una rimozione fallita restituiva comunque
    True (retry immediato senza controllo della deadline). Si rimuove SOLO il lock di un possessore DEAD; ALIVE, UNKNOWN o senza identita'
    valida non si rimuovono mai."""
    lock = Path(lock_path)
    st, held = holder_status(lock)
    if st == ABSENT:
        return True
    if st == INVALID:
        return False
    state, _why = owner_state(held)
    if state == ALIVE and _own_leftover(lock, held, _HELD):
        state = DEAD
    if state != DEAD:
        return False
    seen = held["token"]
    reap = lock.with_name(lock.name + ".reap")
    mine = take_reaper(reap, deadline)
    if mine is None:
        return False
    try:
        if _expired(deadline):
            return False                                       # Round Q F10: marcatore ottenuto oltre la deadline: non si agisce
        again = holder(reap)
        if again is None or again["token"] != mine:           # il marcatore non e' piu' nostro (dopo una pausa qualsiasi): non si agisce
            return False
        st2, now = holder_status(lock)
        if st2 == ABSENT or (st2 == VALID and now["token"] != seen):
            return True                                        # cambiato nel frattempo: non e' piu' quello esaminato (progresso)
        if st2 == INVALID:
            return False                                       # sostituito da un file senza identita': nessun progresso
        if remove_if_token(lock, seen, deadline=deadline):
            return True
        return _progressed(lock, seen)                         # rimozione fallita: progresso solo se nel frattempo e' cambiato
    finally:
        release_reaper(reap, mine)


class LateAcquisitionError(TimeoutError):
    """Round R F10: l'acquisizione e' riuscita DOPO la deadline, quindi la proprieta' NON e' concessa. L'eccezione dice la VERITA' sul rilascio:
    `cleanup_removed` (True solo se il lock non c'e' piu' per merito del nostro rilascio o perche' non c'era), `residual` (none | own_leftover |
    foreign | invalid), `cleanup_limit_s` (il limite SEPARATO usato per il rilascio: l'attesa totale e' al piu' timeout + cleanup_limit_s).
    Un residuo proprio NON e' recuperabile da altri processi finche' questo processo e' vivo (e' il comportamento corretto: un lock di un
    possessore vivo non si toglie); lo recupera questo stesso processo alla prossima acquisizione, o chiunque dopo la sua morte."""

    def __init__(self, label: str, name: str, cleanup_removed: bool, residual: str, cleanup_limit_s: float):
        self.label, self.name = label, name
        self.cleanup_removed, self.residual, self.cleanup_limit_s = cleanup_removed, residual, cleanup_limit_s
        if cleanup_removed:
            msg = "%s lock acquired after the deadline: ownership refused, lock removed (residual=none): %s" % (label, name)
        else:
            msg = ("%s lock acquired after the deadline: ownership refused, cleanup FAILED, NOT released (residual=%s, cleanup limit %.1fs): %s"
                   % (label, residual, cleanup_limit_s, name))
        super().__init__(msg)


def late_leftovers() -> dict:
    """Residui NOSTRI di rilasci tardivi falliti ANCORA presenti sul disco (percorso -> token): lo stato osservabile del residuo."""
    out = {}
    for p, tok in list(_LATE_LEFTOVERS.items()):
        st, held = holder_status(Path(p))
        if st == VALID and held["token"] == tok:
            out[p] = tok
        else:
            _LATE_LEFTOVERS.pop(p, None)
    return out


def _late_release(path: Path, token: str, label: str) -> LateAcquisitionError:
    """Rilascia l'acquisizione tardiva con un limite SEPARATO (CLEANUP_TIMEOUT_S), ne controlla l'esito e lo classifica leggendo il disco."""
    limit = CLEANUP_TIMEOUT_S
    ok = remove_if_token(path, token, timeout=limit, deadline=time.monotonic() + limit)
    if ok:
        return LateAcquisitionError(label, path.name, True, "none", limit)
    st, held = holder_status(path)
    if st == ABSENT:
        return LateAcquisitionError(label, path.name, True, "none", limit)      # sparito nel frattempo (altrui rimozione di un morto, ecc.)
    if st == VALID and held["token"] == token:
        _LATE_LEFTOVERS[str(path)] = token
        return LateAcquisitionError(label, path.name, False, "own_leftover", limit)
    return LateAcquisitionError(label, path.name, False, "foreign" if st == VALID else "invalid", limit)


class IdentityLock:
    """Sezione critica tra thread e processi: `with IdentityLock(path, timeout=..., label=...):`. TimeoutError se non si ottiene."""

    def __init__(self, path, *, timeout: float | None = None, label: str = "lock"):
        self.path = Path(path)
        self.timeout = timeout
        self.label = label
        self.token = uuid.uuid4().hex

    def __enter__(self):
        timeout = LOCK_TIMEOUT_S if self.timeout is None else self.timeout
        if timeout <= 0:
            raise TimeoutError("%s lock: non-positive timeout, deadline already expired: %s" % (self.label, self.path.name))
        deadline = time.monotonic() + timeout                     # UNICA deadline: lock di thread, pubblicazione, recupero, guardia
        tl = thread_lock(self.path)
        if not tl.acquire(timeout=timeout):
            raise TimeoutError("%s lock busy (threads): %s" % (self.label, self.path.name))
        try:
            payload = _identity_payload("lock", self.token)
            while True:
                if _expired(deadline):                            # Round Q F10: scaduta PRIMA di tentare (anche se l'attesa e' finita nel lock di thread)
                    raise TimeoutError("%s lock busy: %s" % (self.label, self.path.name))
                if publish(self.path, payload):
                    if _expired(deadline):                        # Round Q F10: acquisizione riuscita DOPO la scadenza = fallimento
                        raise _late_release(self.path, self.token, self.label)    # Round R F10: esito del rilascio controllato e dichiarato
                    break
                if recover_if_dead(self.path, deadline=deadline):
                    continue                                       # progresso reale: si riprova (la deadline e' rivalutata al giro dopo)
                time.sleep(min(0.005, _remaining(deadline) or 0.0))
            _HELD.add(str(self.path))
        except BaseException:
            tl.release()
            raise
        self._tl = tl
        return self

    def __exit__(self, *exc):
        try:
            _HELD.discard(str(self.path))
            remove_if_token(self.path, self.token)      # Round O F10: rilascio atomico vincolato al proprio token
        finally:
            self._tl.release()
        return False
