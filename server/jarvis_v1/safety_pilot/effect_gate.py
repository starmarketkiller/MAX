"""Narrow trusted adapter: fixed synthetic destination, claim-bound service.
Checks are not atomic with external revocation; no arbitrary callback or path exposed.
"""
import os
from pathlib import Path
from jarvis_v1.safety_pilot.safety_contract import decide,Decision
from jarvis_v1 import service_delegation as sd

class EffectGate:
    def __init__(self,store,queue,root,*,task_id,tenant,delegation_id,stopped):
        self.store,self.queue=store,queue
        self.root=Path(root).resolve()
        self.task_id,self.tenant,self.delegation_id=task_id,tenant,delegation_id
        self.stopped=stopped
    def check(self,secret):
        p=sd.admit_from_delegation(self.store,secret,queue=self.queue,kinds=["collaboration"])
        p.check()
        scope=(p.task_id==self.task_id and p.tenant_id==self.tenant and
               p.delegation_id==self.delegation_id and p.service_id=="safety-writer")
        if decide("test_isolated",identity_valid=True,scope_valid=scope,stopped=self.stopped(),level=2)!=Decision.ALLOW:
            raise PermissionError("effect denied")
    def publish(self,secret,payload):
        if type(payload) is not bytes or not 1<=len(payload)<=256:raise ValueError("fixture bytes")
        self.check(secret)
        # Exclusive staging, no caller-selected destination.
        stage=self.root/"stage.tmp";dest=self.root/"result.txt"
        with stage.open("xb") as f:
            try:
                f.write(payload);f.flush();os.fsync(f.fileno())
            except Exception:
                f.close();stage.unlink(missing_ok=True);raise
        try:
            self.check(secret)
            os.replace(stage,dest)
        finally:stage.unlink(missing_ok=True)
        return dest
