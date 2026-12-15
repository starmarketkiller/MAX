"""Trusted construction of a native ReAct agent with one bound fixture.
Only controlled synthetic engine in qualification; no arbitrary agent registry.
"""
from openjarvis.agents.native_react import NativeReActAgent
from openjarvis.security.runtime import wire_agent_security
from jarvis_v1.openjarvis_pilot.bound_tool import bound_executor

def make_agent(engine,store,queue,state,root,**scope):
    if state.stopped():raise PermissionError("stopped")
    ex=bound_executor(store,queue,state,root,**scope)
    agent=NativeReActAgent(engine,"fixture-model",tools=list(ex._tools.values()),max_turns=3,temperature=0,max_tokens=96,capability_policy=ex._capability_policy,agent_id=ex._agent_id)
    agent._executor=ex
    wire_agent_security(agent,capability_policy=ex._capability_policy,agent_id=ex._agent_id)
    return agent
