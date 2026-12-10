"""F10 (VEGETA 24fbb850e7): la telemetria Trading distingue ACK di ricezione, persistenza effettiva dell'ea_status e stato
della PROIEZIONE Trading; gli scrittori concorrenti sono serializzati (nessun aggiornamento perso). La correzione Revenue
(funding_v1/revenue_automation.py) e' un'altra cosa: qui si tocca solo trading_v1/ e il percorso /api/ea/push."""
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from trading_v1 import supervisor as sv  # noqa: E402
from trading_v1.ea_bridge import ingest_positions, ingest_positions_detailed  # noqa: E402
from trading_v1.supervisor import TradingSupervisor  # noqa: E402

SERVER = Path(__file__).resolve().parents[1]


def _ev(i):
    return {"kind": "POSITION", "client_id": "ticket:%d" % i, "ticket": i, "position_id": i, "strategy_id": "S"}


# ---- serializzazione degli scrittori
def test_concurrent_threads_with_separate_instances_lose_no_update(tmp_path):
    path = tmp_path / "state.json"
    errors, barrier = [], threading.Barrier(8)

    def worker(base):
        barrier.wait()
        try:
            for k in range(15):
                TradingSupervisor(path).ingest(_ev(base * 100 + k))   # una istanza per richiesta, come in app.py
        except Exception as exc:  # noqa: BLE001
            errors.append(repr(exc))
    ts = [threading.Thread(target=worker, args=(b,)) for b in range(8)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert errors == []
    assert len(TradingSupervisor(path).projection()["records"]) == 8 * 15


CHILD = r'''
import sys
sys.path.insert(0, sys.argv[1])
from trading_v1.supervisor import TradingSupervisor
base = int(sys.argv[3])
for k in range(12):
    TradingSupervisor(sys.argv[2]).ingest({"kind": "POSITION", "client_id": "ticket:%d" % (base * 100 + k), "ticket": base * 100 + k, "position_id": 1})
'''


def test_concurrent_processes_lose_no_update(tmp_path):
    path = tmp_path / "state.json"
    TradingSupervisor(path)
    procs = [subprocess.Popen([sys.executable, "-I", "-c", CHILD, str(SERVER), str(path), str(b)], stderr=subprocess.PIPE) for b in range(4)]
    outs = [p.communicate(timeout=120) for p in procs]
    assert [p.returncode for p in procs] == [0, 0, 0, 0], outs
    assert len(TradingSupervisor(path).projection()["records"]) == 4 * 12


def test_state_file_is_always_valid_json_while_writers_run(tmp_path):
    path = tmp_path / "state.json"
    book = TradingSupervisor(path)
    stop, bad = threading.Event(), []

    def reader():
        while not stop.is_set():
            try:
                json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                continue
            except PermissionError:
                continue                     # Windows: file momentaneamente in sostituzione
            except ValueError as exc:
                bad.append(repr(exc))
    t = threading.Thread(target=reader); t.start()
    try:
        for i in range(60):
            book.ingest(_ev(i))
    finally:
        stop.set(); t.join()
    assert bad == []


def test_stale_lock_does_not_block_forever(tmp_path):
    """Round N F10: un lock ORFANO (possessore identificato e morto) non blocca per sempre. Un lockfile senza identita' NON si
    considera piu' orfano per anzianita' (vedi test_round_m_f10::test_unreadable_lock_is_never_removed_by_age)."""
    import json, subprocess, sys
    path = tmp_path / "state.json"
    book = TradingSupervisor(path)
    lock = path.with_name(path.name + ".lock")
    dead = subprocess.Popen([sys.executable, "-I", "-c", "pass"]); dead.wait()
    lock.write_text(json.dumps({"pid": dead.pid, "pid_ctime": None, "token": "T-ORFANO"}))
    old = time.time() - 120
    os.utime(lock, (old, old))
    assert book.ingest(_ev(1))["state"] == "CONFIRMED"


def test_held_lock_raises_instead_of_dropping_the_update_silently(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    book = TradingSupervisor(path)
    monkeypatch.setattr(sv, "LOCK_TIMEOUT_S", 0.2)
    lock = path.with_name(path.name + ".lock")
    lock.write_text("x")                                   # lock fresco, tenuto da qualcun altro
    with pytest.raises(TimeoutError):
        book.ingest(_ev(1))
    lock.unlink()
    assert book.projection()["records"] == []              # nessuna scrittura parziale


def test_all_mutators_take_the_lock(tmp_path, monkeypatch):
    book = TradingSupervisor(tmp_path / "state.json")
    entered = []
    real = sv.TradingSupervisor._exclusive

    def spy(self):
        entered.append(1)
        return real(self)
    monkeypatch.setattr(sv.TradingSupervisor, "_exclusive", spy)
    book.ingest(_ev(1))
    book.resolve_timeout("ticket:1", {})
    book.review_demo({}, {})
    book.review_live({}, {}, {}, {})
    assert len(entered) == 4


# ---- rapporto per posizione
def test_detailed_ingest_reports_recorded_skipped_and_failed(tmp_path, monkeypatch):
    book = TradingSupervisor(tmp_path / "state.json")
    real = book.ingest

    def flaky(event):
        if event["ticket"] == 3:
            raise ValueError("boom")
        return real(event)
    monkeypatch.setattr(book, "ingest", flaky)
    rep = ingest_positions_detailed(book, {"positions": [{"ticket": 1}, {"ticket": 2}, {"ticket": 3}, {"strategy": "X"}, "junk"]})
    assert [r["ticket"] for r in rep["recorded"]] == [1, 2]
    assert rep["skipped"] == 2 and rep["failed"] == [{"ticket": 3, "error": "ValueError"}]


def test_ingest_positions_keeps_its_old_contract(tmp_path):
    book = TradingSupervisor(tmp_path / "state.json")
    assert [r["ticket"] for r in ingest_positions(book, {"positions": [{"ticket": 5}]})] == [5]
    assert ingest_positions(book, {}) == [] and ingest_positions(book, {"positions": "x"}) == []


# ---- ACK vs persistenza vs proiezione
@pytest.fixture()
def api(tmp_path, monkeypatch):
    import app as backend
    monkeypatch.delenv("NEXUS_TRADING_STATE", raising=False)
    with TestClient(backend.app) as c:
        yield backend, c, tmp_path, monkeypatch


def _push(backend, c, positions=None):
    body = {"magic": 990077, "symbol": "XAUUSD", "balance": 1000, "equity": 1001}
    if positions is not None:
        body["positions"] = positions
    return c.post("/api/ea/push", headers={"X-Nexus-Token": backend.BRIDGE_TOKEN}, json=body)


def test_ack_reports_projection_not_configured_when_no_state_path(api):
    backend, c, _tmp, _mp = api
    r = _push(backend, c, [{"ticket": 1, "strategy": "MACD"}])
    j = r.json()
    assert r.status_code == 200 and j["ok"] is True
    assert j["persisted"] == {"ea_status": True} and j["trading_projection"]["state"] == "NOT_CONFIGURED"


def test_ack_reports_applied_with_count(api):
    backend, c, tmp, mp = api
    mp.setenv("NEXUS_TRADING_STATE", str(tmp / "t.json"))
    j = _push(backend, c, [{"ticket": 11, "strategy": "MACD"}, {"ticket": 12, "strategy": "SAR"}]).json()
    assert j["ok"] is True and j["trading_projection"] == {"state": "APPLIED", "positions_recorded": 2, "positions_failed": 0}
    assert len(TradingSupervisor(tmp / "t.json").projection()["records"]) == 2


def test_ack_stays_ok_but_reports_failed_projection(api):
    backend, c, tmp, mp = api
    mp.setenv("NEXUS_TRADING_STATE", str(tmp / "t.json"))

    def boom(*a, **k):
        raise OSError("disco pieno")
    mp.setattr(backend, "_ingest_ea_positions_detailed", boom)
    r = _push(backend, c, [{"ticket": 21}])
    j = r.json()
    assert r.status_code == 200 and j["ok"] is True                    # ricezione confermata: lo stato dell'EA e' persistito
    assert j["persisted"]["ea_status"] is True
    assert j["trading_projection"]["state"] == "FAILED" and j["trading_projection"]["error"] == "OSError"
    assert "disco pieno" not in json.dumps(j)                           # nessun dettaglio interno in chiaro


def test_ack_reports_partial_projection(api):
    backend, c, tmp, mp = api
    mp.setenv("NEXUS_TRADING_STATE", str(tmp / "t.json"))
    real = backend._ingest_ea_positions_detailed

    def partial(sup, data):
        rep = real(sup, data)
        rep["failed"].append({"ticket": 99, "error": "ValueError"})
        return rep
    mp.setattr(backend, "_ingest_ea_positions_detailed", partial)
    j = _push(backend, c, [{"ticket": 31}]).json()
    assert j["trading_projection"] == {"state": "PARTIAL", "positions_recorded": 1, "positions_failed": 1}


def test_ea_status_is_persisted_even_if_the_projection_fails(api):
    backend, c, tmp, mp = api
    mp.setenv("NEXUS_TRADING_STATE", str(tmp / "t.json"))
    mp.setattr(backend, "_ingest_ea_positions_detailed", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    _push(backend, c, [{"ticket": 41}])
    with backend._conn() as conn:
        row = conn.execute("SELECT payload FROM ea_status WHERE key=?", ("990077:XAUUSD",)).fetchone()
    assert row is not None and json.loads(row[0])["symbol"] == "XAUUSD"
