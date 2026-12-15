import os as _os, sys as _sys
import pytest as _pytest
_OJ = _os.environ.get("NEXUS_OPENJARVIS_SRC", r"C:\Users\User\ClaudeWork\NEXUS-RESEARCH\OPENJARVIS_ADAPTATION_06\upstream\src")
if _os.path.isdir(_OJ) and _OJ not in _sys.path:
    _sys.path.append(_OJ)
_pytest.importorskip("openjarvis", reason="optional pilot: OpenJarvis source not available")
import unittest,json
from unittest.mock import patch
import test_openjarvis_pilot_bound_tool_02 as test_bound_tool
from jarvis_v1.openjarvis_pilot.react_binding import make_agent

class Scripted:
    def __init__(self,actions):self.actions=iter(actions)
    def generate(self,*a,**kw):return {"content":next(self.actions),"usage":{}}

def action(content="approved",name="nexus_fixture"):
    return "Action: "+name+"\nAction Input: "+json.dumps({"content":content})

class Tests(unittest.TestCase):
    def setUp(self):
        self.b=test_bound_tool.Tests();self.b.setUp();self.addCleanup(self.b.doCleanups)
    def run_agent(self,actions,before=None):
        b=self.b
        a=make_agent(Scripted(actions),b.base.store,b.base.o.queue,b.state,b.root,**b.args)
        if before:before()
        with patch.object(a,"_apply_persona",side_effect=lambda x:x),patch("openjarvis.agents.native_react.load_system_prompt_override",return_value=None),patch("openjarvis.agents.native_react.load_few_shot_exemplars",return_value=[]):
            return a.run("synthetic fixture")
    def test_native_agent_effect(self):
        r=self.run_agent([action(),"Final Answer: done"])
        self.assertTrue(r.tool_results[0].success)
        self.assertEqual((self.b.root/"result.txt").read_bytes(),b"approved")
    def test_wrong_content(self):
        r=self.run_agent([action("wrong"),"Final Answer: done"])
        self.assertFalse(r.tool_results[0].success)
        self.assertFalse((self.b.root/"result.txt").exists())
    def test_unknown_tool(self):
        r=self.run_agent([action(name="unregistered"),"Final Answer: done"])
        self.assertFalse(r.tool_results[0].success)
    def test_stop_after_construction(self):
        r=self.run_agent([action(),"Final Answer: done"],lambda:self.b.state.change(self.b.base.owner,"STOP",2))
        self.assertFalse(r.tool_results[0].success)
        self.assertFalse((self.b.root/"result.txt").exists())
    def test_replay_new_agent(self):
        self.assertTrue(self.run_agent([action(),"Final Answer: done"]).tool_results[0].success)
        self.assertFalse(self.run_agent([action(),"Final Answer: done"]).tool_results[0].success)
