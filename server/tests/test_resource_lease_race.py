"""VEGETA 26140134cf: esclusione del lease sotto concorrenza reale (processi distinti), non solo in sequenza."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "nexus_heavy_run.py"

CHILD = r'''
import importlib.util, os, sys, time
spec = importlib.util.spec_from_file_location("nhr", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
go = float(sys.argv[2])
while time.time() < go:
    pass
ok, why = m.acquire("race-" + str(os.getpid()))
print("WIN" if ok else "LOSE:" + why)
if ok:
    time.sleep(1.5)      # tiene il lease mentre gli altri provano
'''


def test_exactly_one_of_many_racing_processes_acquires(tmp_path):
    import time
    lock = tmp_path / "heavy.lock"
    env = dict(os.environ, NEXUS_HEAVY_LOCK=str(lock))
    go = time.time() + 3.0
    procs = [subprocess.Popen([sys.executable, "-I", "-c", CHILD, str(TOOL), str(go)], env=env,
                              stdout=subprocess.PIPE, text=True) for _ in range(8)]
    outs = [p.communicate(timeout=60)[0].strip() for p in procs]
    wins = [o for o in outs if o == "WIN"]
    assert len(wins) == 1, outs
    assert all(o == "WIN" or o.startswith("LOSE:") for o in outs), outs


def test_losers_never_overwrite_the_holder_record(tmp_path):
    lock = tmp_path / "heavy.lock"
    lock.write_text(json.dumps({"pid": os.getpid(), "owner": "holder", "started": "x"}), encoding="utf-8")
    env = dict(os.environ, NEXUS_HEAVY_LOCK=str(lock))
    code = ("import importlib.util,sys;s=importlib.util.spec_from_file_location('n',sys.argv[1]);m=importlib.util.module_from_spec(s);"
            "s.loader.exec_module(m);print(m.acquire('intruder'))")
    out = subprocess.run([sys.executable, "-I", "-c", code, str(TOOL)], env=env, capture_output=True, text=True, timeout=30).stdout
    assert "False" in out and "BUSY_OWNER_holder" in out
    assert json.loads(lock.read_text(encoding="utf-8"))["owner"] == "holder"


def test_an_unreadable_lock_blocks_acquisition_and_model_loading(tmp_path, monkeypatch):
    lock = tmp_path / "heavy.lock"
    lock.write_text("", encoding="utf-8")        # creato ma non ancora scritto / scrittore interrotto
    env = dict(os.environ, NEXUS_HEAVY_LOCK=str(lock))
    code = ("import importlib.util,sys;s=importlib.util.spec_from_file_location('n',sys.argv[1]);m=importlib.util.module_from_spec(s);"
            "s.loader.exec_module(m);print(m.acquire('x'))")
    out = subprocess.run([sys.executable, "-I", "-c", code, str(TOOL)], env=env, capture_output=True, text=True, timeout=30).stdout
    assert "False" in out and "LOCK_UNREADABLE" in out
    sys.path.insert(0, str(ROOT / "server"))
    from orchestrator_v1.core import resource_lease as rl
    monkeypatch.delenv("NEXUS_RESOURCE_LEASE_DISABLED", raising=False)
    allowed, why = rl.model_load_allowed(lock)
    assert allowed is False and "UNREADABLE" in why
