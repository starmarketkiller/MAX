# Gate 02 port of NEXUS-RESEARCH/DEPENDENCY_IMPACT_01/test_impact.py (source sha256 29d57bf5fb2b6d9f873371e1673bca794d19b1afb2444daafc5a65cb8747a5a5); advisory only, no execution authority.
import unittest,tempfile
from pathlib import Path
from unittest.mock import patch
from orchestrator_v1.core.shared_cognitive_state import SharedCognitiveState
from orchestrator_v1.core.execution_control import ExecutionControl
from orchestrator_v1.core.dependency_impact import impact
class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.s=SharedCognitiveState(Path(t.name)/"shared.json")
        self.p=self.s.provenance("fixture",confidence="VERIFIED")
        for i,deps in [("A",[]),("B",["A"]),("C",["B"]),("D",[])]:
            row=dict(id=i,name=i,status="BACKLOG",owner="fixture",provenance=self.p,dependencies=deps)
            self.s.upsert_workstream(row)
            self.s.apply_work_graph_transaction(lambda g,r=row:ExecutionControl._sync_edges(g,r))
    def test_transitive(self):
        before=self.s.path.read_bytes()
        self.assertEqual(impact(self.s,["A"])["affected"],["B","C"])
        self.assertEqual(self.s.path.read_bytes(),before)
    def test_direction(self):self.assertEqual(impact(self.s,["C"])["affected"],[])
    def test_unrelated(self):self.assertEqual(impact(self.s,["D"])["affected"],[])
    def test_unknown(self):self.assertEqual(impact(self.s,["X"])["status"],"UNKNOWN")
    def test_cycle(self):
        self.s.set_dependencies([dict(from_id="A",to_id="B",relation="DEPENDS_ON"),dict(from_id="B",to_id="A",relation="DEPENDS_ON")],provenance=self.p)
        self.assertEqual(impact(self.s,["A"])["affected"],["B"])
    def test_dangling(self):
        self.s.set_dependencies([dict(from_id="B",to_id="X",relation="DEPENDS_ON")],provenance=self.p)
        self.assertEqual(impact(self.s,["A"])["status"],"UNKNOWN")
    def test_semantic(self):
        self.s.set_dependencies([dict(from_id="B",to_id="A",relation="CORRELATED_BUT_DISTINCT")],provenance=self.p)
        r=impact(self.s,["A"]);self.assertEqual(r["affected"],[]);self.assertEqual(r["status"],"REVIEW_REQUIRED")
    def test_changed_snapshot(self):
        real=self.s.snapshot;first=real();second=real();second["revision"]+=1
        with patch.object(self.s,"snapshot",side_effect=[first,second]):self.assertEqual(impact(self.s,["A"])["status"],"UNKNOWN")
