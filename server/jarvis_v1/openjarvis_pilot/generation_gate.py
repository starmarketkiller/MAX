"""Cooperative generation-time admission, not resource lease or OS containment."""
from jarvis_v1 import service_delegation as sd
from jarvis_v1.openjarvis_pilot.react_binding import make_agent

class GuardedEngine:
    def __init__(self,engine,principal,state):
        self.engine,self.principal,self.state=engine,principal,state
    def generate(self,*args,**kwargs):
        self.principal.check()
        if self.state.stopped():raise PermissionError("generation stopped")
        return self.engine.generate(*args,**kwargs)

def guarded_agent(engine,store,queue,state,root,**scope):
    p=sd.admit_from_delegation(store,scope["secret"],queue=queue,kinds=["collaboration"])
    if (p.task_id,p.tenant_id,p.delegation_id)!=(scope["task_id"],scope["tenant"],scope["delegation_id"]):raise PermissionError("scope mismatch")
    return make_agent(GuardedEngine(engine,p,state),store,queue,state,root,**scope)
