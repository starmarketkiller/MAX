import os as _os, sys as _sys
import pytest as _pytest
_OJ = _os.environ.get("NEXUS_OPENJARVIS_SRC", r"C:\Users\User\ClaudeWork\NEXUS-RESEARCH\OPENJARVIS_ADAPTATION_06\upstream\src")
if _os.path.isdir(_OJ) and _OJ not in _sys.path:
    _sys.path.append(_OJ)
_pytest.importorskip("openjarvis", reason="optional pilot: OpenJarvis source not available")
import unittest
from types import SimpleNamespace
import test_openjarvis_pilot_react_binding_02 as r
from jarvis_v1.openjarvis_pilot.evidence_packet import fixture_packet,now_iso

class Tests(unittest.TestCase):
    def setUp(self):
        self.b=r.Tests();self.b.setUp();self.addCleanup(self.b.doCleanups)
    def packet(self,result):
        b=self.b.b
        return fixture_packet(task_id=b.base.tid,root=b.root,delegation_id=b.g.delegation_id,payload=b"approved",result=result,start=now_iso())
    def test_real_effect(self):
        p=self.packet(self.b.run_agent([r.action(),"Final Answer: done"]))
        self.assertEqual(p["decision"],"FIXTURE_EFFECT_OBSERVED")
        self.assertEqual(p["confidence"],"UNKNOWN")
    def test_false_claim(self):
        p=self.packet(self.b.run_agent([r.action("wrong"),"Final Answer: done"]))
        self.assertEqual(p["decision"],"RECONCILIATION_REQUIRED")
        self.assertEqual(p["artifacts_created"],[])
    def test_missing_effect(self):
        result=self.b.run_agent([r.action(),"Final Answer: done"])
        (self.b.b.root/"result.txt").unlink()
        self.assertEqual(self.packet(result)["decision"],"RECONCILIATION_REQUIRED")
    def test_tampered_effect(self):
        result=self.b.run_agent([r.action(),"Final Answer: done"])
        (self.b.b.root/"result.txt").write_bytes(b"tampered")
        self.assertEqual(self.packet(result)["decision"],"RECONCILIATION_REQUIRED")
    def test_missing_reservation(self):
        result=self.b.run_agent([r.action(),"Final Answer: done"])
        (self.b.b.root/("consumed-"+self.b.b.g.delegation_id)).unlink()
        self.assertEqual(self.packet(result)["decision"],"RECONCILIATION_REQUIRED")
    def test_no_tool(self):
        self.assertEqual(self.packet(SimpleNamespace(content="done",tool_results=[]))["decision"],"RECONCILIATION_REQUIRED")
