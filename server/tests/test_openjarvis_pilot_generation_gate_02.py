import os as _os, sys as _sys
import pytest as _pytest
_OJ = _os.environ.get("NEXUS_OPENJARVIS_SRC", r"C:\Users\User\ClaudeWork\NEXUS-RESEARCH\OPENJARVIS_ADAPTATION_06\upstream\src")
if _os.path.isdir(_OJ) and _OJ not in _sys.path:
    _sys.path.append(_OJ)
_pytest.importorskip("openjarvis", reason="optional pilot: OpenJarvis source not available")
import unittest
from unittest.mock import patch
import test_openjarvis_pilot_bound_tool_02 as test_bound_tool
from jarvis_v1.openjarvis_pilot.generation_gate import guarded_agent
from jarvis_v1 import service_delegation as sd

class Engine:
    def __init__(self):self.calls=0;self.after=lambda:None
    def generate(self,*args,**kw):
        self.calls+=1
        self.after()
        return {"content":"Action: nexus_fixture\nAction Input: {\"content\":\"approved\"}" if self.calls==1 else "Final Answer: done","usage":{}}

class Tests(unittest.TestCase):
    def setUp(self):
        self.b=test_bound_tool.Tests();self.b.setUp();self.addCleanup(self.b.doCleanups)
        b=self.b;self.e=Engine()
        self.a=guarded_agent(self.e,b.base.store,b.base.o.queue,b.state,b.root,**b.args)
    def run_agent(self):
        with patch.object(self.a,"_apply_persona",side_effect=lambda x:x),patch("openjarvis.agents.native_react.load_system_prompt_override",return_value=None),patch("openjarvis.agents.native_react.load_few_shot_exemplars",return_value=[]):
            return self.a.run("synthetic fixture")
    def test_allowed(self):
        self.assertTrue(self.run_agent().tool_results[0].success);self.assertEqual(self.e.calls,2)
    def test_stop_before_generation(self):
        self.b.state.change(self.b.base.owner,"STOP",2)
        with self.assertRaises(PermissionError):self.run_agent()
        self.assertEqual(self.e.calls,0)
    def test_revoke_before_generation(self):
        sd.revoke(self.b.base.store,self.b.base.owner,self.b.g.delegation_id)
        with self.assertRaises(Exception):self.run_agent()
        self.assertEqual(self.e.calls,0)
    def test_stop_between_turns(self):
        self.e.after=lambda:self.b.state.change(self.b.base.owner,"STOP",2)
        with self.assertRaises(PermissionError):self.run_agent()
        self.assertEqual(self.e.calls,1)
        self.assertFalse((self.b.root/"result.txt").exists())
