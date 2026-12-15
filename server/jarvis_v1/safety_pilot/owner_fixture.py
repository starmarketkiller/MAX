"""Trusted pilot boundary: owner-issued claim-bound delegation for one exact fixture.
Not an approval UI, receipt mint, or permission to deploy.
"""
import hashlib
from jarvis_v1 import service_delegation as sd
from jarvis_v1.safety_pilot.effect_gate import EffectGate

def issue_fixture(store,owner,queue,task_id,claim_token,payload):
    if type(payload) is not bytes or not 1<=len(payload)<=256:raise ValueError("fixture")
    owner.check()
    # Existing owner-session-only issuance, scope includes exact content.
    kind="fixture:"+hashlib.sha256(payload).hexdigest()
    return sd.issue(store,owner,service_id="safety-writer",kinds=["collaboration",kind],ttl_s=30,queue=queue,task_id=task_id,claim_token=claim_token)

class OwnerFixtureGate(EffectGate):
    def __init__(self,*args,payload,**kwargs):
        super().__init__(*args,**kwargs)
        self.expected=hashlib.sha256(payload).hexdigest()
    def check(self,secret):
        sd.admit_from_delegation(self.store,secret,queue=self.queue,kinds=["collaboration","fixture:"+self.expected]).check()
        super().check(secret)
    def publish(self,secret,payload):
        if type(payload) is not bytes or hashlib.sha256(payload).hexdigest()!=self.expected:raise PermissionError("content mismatch")
        if (self.root/"result.txt").exists():raise PermissionError("already published")
        return super().publish(secret,payload)
