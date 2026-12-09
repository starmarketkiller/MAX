"""Actual pinned producers + real local HTTP/API/SQLite, SYNTHETIC input only."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import chart_recognizer_lab as lab
from chart_recognizer_bridge import call_worker, DEFAULT_LOCK, DS, canonical

ORIGIN = "http://127.0.0.1:19042"
CODE = "synthetic-test-activation-00000000"


@pytest.fixture(scope="module")
def input_fixture():
    return call_worker({"operation": "fixture"})


def client(path, fixture, lifecycle=None):
    app = lab.create_app(path, CODE, fixture=fixture, lifecycle_fixture=lifecycle)
    c = TestClient(app, base_url=ORIGIN, headers={"origin": ORIGIN})
    assert c.post("/lab/activate", json={"code": CODE}).status_code == 200
    return c


def new(c, mode="EXPLORE", cutoff=None):
    body = {"mode": mode}
    if cutoff is not None:
        body["cutoff"] = cutoff
    r = c.post("/api/chart/lab/new", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def ohlc(c, tf="M15", headers=None, **extra):
    return c.get("/api/chart/ohlc", params={"source": DS, "symbol": "GOLD", "tf": tf, **extra}, headers=headers)


def test_actual_three_producers_same_input_hash_and_real_versions(tmp_path, input_fixture):
    c = client(tmp_path / "lab.db", input_fixture)
    new(c)
    r = c.get("/api/chart/lab/recognize?tf=M15")
    assert r.status_code == 200, r.text
    docs = r.json()["batches"]
    assert {d["source"] for d in docs} == {"MGCORE", "MGCORE_SWING", "TE03"}
    assert len({d["producer_provenance"]["input_sha256"] for d in docs}) == 1
    assert len({d["producer_provenance"]["closed_bars_sha256"] for d in docs}) == 1
    counts = {d["source"]: len(d["records"]) for d in docs}
    assert counts == {"MGCORE": 712, "MGCORE_SWING": 55, "TE03": 31}
    assert docs[0]["records"][0]["engine_version"] == "MGCORE-0.2.0-ISOLATED_CANDIDATE"
    assert docs[0]["producer_provenance"]["params"]["swing_only"] is False
    assert docs[1]["producer_provenance"]["params"]["swing_only"] is True
    assert all(r["engine_version"].startswith("te03-") for r in docs[2]["records"])
    assert all(len(r["anchor_points"]) == 1 for r in docs[2]["records"] if r["type"].startswith("TE_LEVEL"))
    broken = [r for r in docs[2]["records"] if r["native_state"] == "BROKEN"]
    assert len(broken) == 2 and all(not r["usable_at_cutoff"] for r in broken)


@pytest.mark.parametrize("tf,step", [("M1",60),("M5",300),("M15",900),("M30",1800),("H1",3600),("H4",14400),("D1",86400)])
def test_replay_closed_bars_cutoff_every_supported_frame(tmp_path, input_fixture, tf, step):
    c = client(tmp_path / "lab.db", input_fixture)
    cutoff = input_fixture["m1"][600][0] // 1000 + 30
    new(c, "REPLAY", cutoff)
    r = ohlc(c, tf, before=9999999999, limit=5000)
    assert r.status_code == 200
    assert all(b["time"] + step <= cutoff for b in r.json()["bars"])
    assert "m1" not in r.json() and "manual_reference" not in r.json()


def test_agent_capability_cannot_escape_through_full_session_cookie_or_switch_mode(tmp_path, input_fixture):
    c = client(tmp_path / "lab.db", input_fixture)
    cutoff = input_fixture["m1"][400][0] // 1000
    original = new(c, "REPLAY", cutoff)
    token = c.post("/api/chart/lab/capability").json()["authorization"]
    new(c, "EXPLORE")  # Browser controller now has a different full-history session.
    scoped = {"authorization": token}
    assert c.get("/api/chart/lab/state", headers=scoped).json()["sid"] == original["sid"]
    assert all(b["time"] + 900 <= cutoff for b in ohlc(c, headers=scoped).json()["bars"])
    assert c.post("/api/chart/lab/new", json={"mode":"EXPLORE"}, headers=scoped).status_code == 403
    assert c.post("/api/chart/lab/advance", json={"cutoff":cutoff+900}, headers=scoped).status_code == 403
    assert c.get("/api/chart/ohlc", headers={"authorization":"LabReplay invalid"}).status_code == 401


@pytest.mark.parametrize("path", ["/api/ready","/api/chart/raw","/api/chart/demo","/api/chart/geometry/sessions",
    "/api/ea/command","/api/local_bridge/poll","/api/admin","/api/chart/lab/capability"])
def test_decision_capability_denies_all_alternative_paths(tmp_path, input_fixture, path):
    c = client(tmp_path / "lab.db", input_fixture)
    new(c, "REPLAY", input_fixture["m1"][300][0] // 1000)
    token = c.post("/api/chart/lab/capability").json()["authorization"]
    assert c.get(path, headers={"authorization":token}).status_code == 403


@pytest.mark.parametrize("suffix", ["&cutoff=9999999999","&mode=EXPLORE","&tf=H1","&dataset=other"])
def test_query_override_and_duplicates_are_rejected(tmp_path, input_fixture, suffix):
    c = client(tmp_path / "lab.db", input_fixture)
    new(c, "REPLAY")
    assert c.get(f"/api/chart/ohlc?source={DS}&symbol=GOLD&tf=M15{suffix}").status_code == 422


def test_future_poison_does_not_change_api_bars_or_computed_prefix(tmp_path, input_fixture):
    T = input_fixture["m1"][600][0] // 1000
    poisoned = copy.deepcopy(input_fixture)
    for r in poisoned["m1"]:
        if r[0] >= T*1000:
            for i in range(1,5): r[i] *= 7
    clients = [client(tmp_path / f"lab{i}.db", f) for i,f in enumerate((input_fixture,poisoned))]
    results=[]
    for c in clients:
        new(c,"REPLAY",T)
        bars=ohlc(c).json(); structures=c.get("/api/chart/lab/recognize?tf=M15").json()["batches"]
        results.append((bars["bars"], bars["dataset_version"], structures))
    assert results[0] == results[1]


def test_invalidation_historical_visible_unusable_and_denied_by_decision_api(tmp_path, input_fixture):
    r = call_worker({"operation":"recognize","m1":input_fixture["m1"],"minutes":15,"tf":"M15"})["batches"][0]["raw"][0]
    at = r["valid_from"] + 60000
    c=client(tmp_path/"lab.db",input_fixture,{"id":r["structure_id"],"at":at})
    s=new(c,"REPLAY",r["valid_from"]//1000)
    docs=c.get("/api/chart/lab/recognize?tf=M15").json()["batches"]
    before=next(x for d in docs if d["source"]=="MGCORE" for x in d["records"] if x["id"]==r["structure_id"])
    assert before["usable_at_cutoff"]
    c.post("/api/chart/lab/advance",json={"cutoff":at//1000,"expected_generation":s["generation"]})
    docs=c.get("/api/chart/lab/recognize?tf=M15").json()["batches"]
    after=next(x for d in docs if d["source"]=="MGCORE" for x in d["records"] if x["id"]==r["structure_id"])
    assert after["status_at_cutoff"]=="INVALIDATED" and not after["usable_at_cutoff"]
    assert after["lifecycle_origin"]=="SYNTHETIC_TEST_EVENT_NOT_RECOGNIZER"
    denied=c.post("/api/chart/lab/decisions",json={"expected_generation":2,"tf":"M15","structure_ids":["MGCORE:"+r["structure_id"]],"outcome":"BUY"})
    assert denied.status_code==403


def test_old_decision_snapshot_is_immutable_after_advance_and_restart(tmp_path, input_fixture):
    c=client(tmp_path/"lab.db",input_fixture)
    s=new(c,"REPLAY",input_fixture["m1"][600][0]//1000)
    receipt=c.post("/api/chart/lab/decisions",json={"expected_generation":1,"tf":"M15","structure_ids":[],"outcome":"WAIT"})
    assert receipt.status_code==200
    original=receipt.json()
    token=c.post("/api/chart/lab/capability").json()["authorization"]
    assert c.post("/api/chart/lab/decisions",json={"expected_generation":1,"tf":"M15","structure_ids":[],"outcome":"BUY"}).status_code==409
    c.post("/api/chart/lab/advance",json={"expected_generation":1,"cutoff":s["cutoff"]+900})
    assert c.get("/api/chart/lab/decisions").json()["decisions"]==[original]
    restarted=client(tmp_path/"lab.db",input_fixture)
    restarted.cookies.set("lab_sid",s["sid"])
    assert restarted.get("/api/chart/lab/decisions").json()["decisions"]==[original]
    assert restarted.get("/api/chart/lab/state",headers={"authorization":token}).status_code==401


def test_geometry_uses_existing_store_and_persists_but_is_excluded_from_replay(tmp_path, input_fixture):
    path=tmp_path/"lab.db";c=client(path,input_fixture);new(c)
    sid=c.post("/api/chart/geometry/sessions",json={"name":"synthetic manual"}).json()["session_id"]
    body={"type":"hline","symbol":"GOLD","dataset_id":DS,"clock_basis":"UTC","timeframe_origin":"M15",
          "anchors":[{"t":input_fixture["m1"][30][0]//1000,"price":110}],"name":"MANUAL SYNTHETIC, not owner"}
    assert c.post(f"/api/chart/geometry/sessions/{sid}/objects",json=body).status_code==200
    restarted=client(path,input_fixture);new(restarted)
    assert len(restarted.get(f"/api/chart/geometry/sessions/{sid}").json()["geometries"])==1
    new(restarted,"REPLAY")
    assert restarted.get(f"/api/chart/geometry/sessions/{sid}").json()["geometries"]==[]
    assert restarted.post(f"/api/chart/geometry/sessions/{sid}/objects",json=body).status_code==403


def test_stale_worker_response_after_generation_change_returns_no_batch(tmp_path,input_fixture,monkeypatch):
    c=client(tmp_path/"lab.db",input_fixture);s=new(c,"REPLAY",input_fixture["m1"][600][0]//1000)
    entered,release=threading.Event(),threading.Event();real=lab.call_worker
    def blocked(*a,**k):
        result=real(*a,**k);entered.set();assert release.wait(5);return result
    monkeypatch.setattr(lab,"call_worker",blocked)
    with ThreadPoolExecutor() as pool:
        future=pool.submit(c.get,"/api/chart/lab/recognize?tf=M15")
        assert entered.wait(5)
        assert c.post("/api/chart/lab/advance",json={"expected_generation":1,"cutoff":s["cutoff"]+900}).status_code==200
        release.set();r=future.result()
    assert r.status_code==409 and "batches" not in r.json()


def test_missing_producer_fails_closed_and_resource_limit_is_explicit(tmp_path,input_fixture):
    c=client(tmp_path/"lab.db",input_fixture);new(c)
    denied=c.get("/api/chart/lab/recognize?tf=M1")
    assert denied.status_code==503 and "200_CLOSED_BARS_NO_TRUNCATION" in denied.text
    c2=TestClient(lab.create_app(tmp_path/"bad.db",CODE,fixture=input_fixture,producer_lock=tmp_path/"missing.json"),base_url=ORIGIN,headers={"origin":ORIGIN})
    c2.post("/lab/activate",json={"code":CODE});new(c2)
    assert c2.get("/api/chart/lab/recognize?tf=M15").status_code==503


def test_unauthorized_wrong_host_and_origin_do_not_access_any_price(tmp_path,input_fixture):
    app=lab.create_app(tmp_path/"lab.db",CODE,fixture=input_fixture)
    c=TestClient(app,base_url=ORIGIN)
    assert ohlc(c).status_code==401
    assert c.post("/lab/activate",json={"code":CODE}).status_code==403
    assert c.get("/api/chart/sources",headers={"host":"outside.example"}).status_code==403


def test_lock_inventory_is_verified_before_any_helper_executes(tmp_path):
    lock=json.loads(DEFAULT_LOCK.read_text(encoding="utf-8"))
    root=tmp_path/"untrusted";root.mkdir();marker=tmp_path/"executed"
    (root/"evil.py").write_text(f"open({str(marker)!r},'w').write('BAD')",encoding="utf-8")
    lock["roots"]["comparison"]=str(root)
    f=tmp_path/"lock.json";f.write_text(json.dumps(lock),encoding="utf-8")
    with pytest.raises(ValueError): call_worker({"operation":"fixture"},f)
    assert not marker.exists()
