"""Fixed trusted local fixture through native ToolExecutor; no general authority."""
from openjarvis.tools._stubs import BaseTool,ToolSpec
from openjarvis.core.types import ToolResult
from jarvis_v1.openjarvis_pilot.nexus_executor import fixture_executor
from jarvis_v1.safety_pilot.consumption_gate import ConsumptionGate
from jarvis_v1 import service_delegation as sd

class BoundFixture(BaseTool):
    tool_id="nexus_fixture"
    def __init__(self,gate,secret):
        self.gate,self.secret=gate,secret
    @property
    def spec(self):
        return ToolSpec(name=self.tool_id,description="Publish approved synthetic fixture",parameters={"type":"object","properties":{"content":{"type":"string"}},"required":["content"],"additionalProperties":False},required_capabilities=["tool:invoke"])
    def execute(self,**params):
        try:
            if set(params)!={"content"} or type(params["content"]) is not str:raise ValueError("invalid arguments")
            self.gate.publish(self.secret,params["content"].encode("utf-8"))
            return ToolResult(tool_name=self.tool_id,content="fixture published")
        except Exception:
            return ToolResult(tool_name=self.tool_id,content="fixture denied or outcome uncertain",success=False)

def bound_executor(store,queue,state,root,*,secret,task_id,tenant,delegation_id,payload):
    p=sd.admit_from_delegation(store,secret,queue=queue,kinds=["collaboration"])
    if (p.task_id,p.tenant_id,p.delegation_id)!=(task_id,tenant,delegation_id):raise PermissionError("scope mismatch")
    gate=ConsumptionGate(store,queue,root,task_id=task_id,tenant=tenant,delegation_id=delegation_id,stopped=state.stopped,payload=payload)
    return fixture_executor(BoundFixture(gate,secret),p,state.stopped)
