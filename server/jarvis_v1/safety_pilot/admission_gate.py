"""Experimental dispatcher boundary; owner principal is server-derived.
This does not replace execution-time mediation or OS isolation.
"""
from jarvis_v1.safety_pilot.safety_contract import decide,Decision
class AdmissionGate:
    def __init__(self,queue,principal,*,allowed_task,allowed_action,level,stopped):
        self.queue=queue;self.principal=principal
        self.allowed_task=allowed_task;self.allowed_action=allowed_action
        self.level=level;self.stopped=stopped
    def __call__(self,task_id):
        try:
            self.principal.check()
            record=self.queue.get(task_id)
            m=record["manifest"]
            scope=(task_id==self.allowed_task and record.get("action")==self.allowed_action
                   and m["created_by"]==self.principal.subject and m["tenant_id"]==self.principal.tenant_id)
            return decide("test_isolated",identity_valid=True,scope_valid=scope,
                          stopped=self.stopped(),level=self.level)==Decision.ALLOW
        except Exception:
            return False
