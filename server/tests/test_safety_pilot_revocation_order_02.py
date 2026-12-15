"""Controlled process ordering, not hostile process isolation."""
import multiprocessing as mp
import time,os
from pathlib import Path
import pytest
from test_safety_pilot_effect_gate_02 import world
from test_safety_pilot_consumption_gate_02 import setup
from jarvis_v1.safety_pilot.consumption_gate import ConsumptionGate
from jarvis_v1 import service_delegation as sd,principal_admission as pa
from orchestrator_v1.core.orchestrator import Orchestrator
from orchestrator_v1.core.identity_lock import IdentityLock

def _publish(q,l,gr,root,tid,tenant,gid,secret,entered,proceed,out,crash):
    o=Orchestrator(queue_path=q,ledger_path=l)
    calls=[0]
    def stopped():
        calls[0]+=1
        # First check is before reservation, second after reservation.
        if calls[0]==2:
            entered.set()
            if crash:os._exit(73)
            if not proceed.wait(8):raise RuntimeError("barrier timeout")
        return False
    gate=ConsumptionGate(sd.DelegationStore(gr),o.queue,root,task_id=tid,tenant=tenant,delegation_id=gid,stopped=stopped,payload=b"approved")
    try:gate.publish(secret,b"approved");out.put("PASS")
    except Exception as e:out.put(type(e).__name__)

def _revoke(gr,gid,entered,done,out):
    owner=pa.admit_from_session("synthetic",lambda _:{"sub":pa.configured_owner_user(),"jti":"safety-revoke","exp":time.time()+300},kinds=["collaboration"])
    entered.set()
    out.put(sd.revoke(sd.DelegationStore(gr),owner,gid))
    done.set()

def _args(world,ctx):
    o,owner,store,g,tid,tok,root,gate=setup(world)
    entered=ctx.Event();proceed=ctx.Event();out=ctx.Queue()
    args=(str(o.queue.path),str(root.parent/"l.jsonl"),str(store.path),str(root),tid,owner.tenant_id,g.delegation_id,g.secret,entered,proceed,out)
    return store,g,root,gate,entered,proceed,out,args

def clean(p):
    p.join(3)
    if p.is_alive():p.terminate();p.join(3)

def test_publish_then_concurrent_revoke(world):
    ctx=mp.get_context("spawn")
    store,g,root,gate,entered,proceed,out,args=_args(world,ctx)
    rentered=ctx.Event();done=ctx.Event();rout=ctx.Queue()
    p=ctx.Process(target=_publish,args=(*args,False))
    r=ctx.Process(target=_revoke,args=(str(store.path),g.delegation_id,rentered,done,rout))
    p.start()
    try:
        assert entered.wait(8)
        r.start()
        try:
            assert rentered.wait(8)
            assert not done.wait(.2)
            assert not (root/"result.txt").exists()
            proceed.set()
            assert out.get(timeout=8)=="PASS"
            assert rout.get(timeout=8) is True
            assert done.wait(8)
            assert (root/"result.txt").read_bytes()==b"approved"
            assert store.load()[g.delegation_id]["revoked"]
        finally:clean(r)
    finally:proceed.set();clean(p)

def test_crash_after_reservation(world):
    ctx=mp.get_context("spawn")
    store,g,root,gate,entered,proceed,out,args=_args(world,ctx)
    p=ctx.Process(target=_publish,args=(*args,True));p.start()
    try:
        assert entered.wait(8);p.join(8)
        assert p.exitcode==73
        assert (root/("consumed-"+g.delegation_id)).exists()
        assert not (root/"result.txt").exists()
        with pytest.raises(PermissionError,match="already consumed"):gate.publish(g.secret,b"approved")
    finally:clean(p)

def test_lock_timeout(world):
    ctx=mp.get_context("spawn")
    store,g,root,gate,entered,proceed,out,args=_args(world,ctx)
    p=ctx.Process(target=_publish,args=(*args,False));p.start()
    try:
        assert entered.wait(8)
        with pytest.raises(TimeoutError):gate.publish(g.secret,b"approved")
        assert not (root/"result.txt").exists()
        proceed.set()
        assert out.get(timeout=8)=="PASS"
    finally:proceed.set();clean(p)
