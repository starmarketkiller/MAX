"""Narrow trusted factory: actual OpenJarvis executor, explicitly granted local fixtures.
No general agent/remote activation. Worker rechecks authorization before invocation.
"""
from openjarvis.tools._stubs import ToolExecutor,BaseTool
from openjarvis.security.capabilities import CapabilityPolicy
from openjarvis.core.types import ToolResult

class GuardedFixture(BaseTool):
    is_local=True
    def __init__(self,tool,principal,stopped):
        self.tool,self.principal,self.stopped=tool,principal,stopped
        self.tool_id=tool.spec.name
    @property
    def spec(self):return self.tool.spec
    def execute(self,**params):
        try:
            self.principal.check()
            if self.stopped():raise PermissionError("stopped")
        except Exception:
            return ToolResult(tool_name=self.tool_id,content="NEXUS admission denied",success=False)
        return self.tool.execute(**params)

def fixture_executor(tool,principal,stopped):
    principal.check()
    if principal.service_id!="safety-writer" or not principal.task_id:
        raise PermissionError("wrong identity")
    if tool.spec.name!="nexus_fixture" or not tool.is_local or list(tool.spec.required_capabilities)!=["tool:invoke"]:
        raise PermissionError("unsupported fixture")
    policy=CapabilityPolicy(default_deny=True)
    policy.grant(principal.subject,"tool:invoke","nexus_fixture")
    return ToolExecutor([GuardedFixture(tool,principal,stopped)],capability_policy=policy,agent_id=principal.subject)
