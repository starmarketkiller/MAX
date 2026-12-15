# Gate 02 port of NEXUS-RESEARCH/DEPENDENCY_IMPACT_02/test_seed_impact.py (source sha256 f815543daff8e9b3780ed34d91c4c5d902dd4770458686a0757321fda666ce1d); advisory only, no execution authority.
import unittest,tempfile
from pathlib import Path
from orchestrator_v1.core.shared_cognitive_state import SharedCognitiveState
from orchestrator_v1.core.execution_control import ExecutionControl,load_seed
from orchestrator_v1.core.dependency_impact_checked import checked_impact
import orchestrator_v1.core.execution_control as ec
A="M1-EXECUTION-CONTROL-V1"
B="M2-MQL5-SAFETY-RUNTIME-VERIFICATION"
C="M3-CONTROLLED-PRODUCTION-ALIGNMENT"
class Tests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.s=SharedCognitiveState(Path(t.name)/"state.json")
        self.control=ExecutionControl(self.s)
        self.seed=load_seed(Path(ec.__file__).resolve().parents[1]/"execution_control_seed_v1.json")
        self.control.import_seed(self.seed)
    def test_seed(self):
        g=self.s.snapshot()["work_graph"]
        self.assertEqual(len(g["workstreams"]),5);self.assertEqual(len(g["dependencies"]),2)
    def test_transitive(self):
        before=self.s.path.read_bytes()
        result=checked_impact(self.s,[A])
        self.assertEqual(result["status"],"IMPACT_CANDIDATE")
        self.assertEqual(result["affected"],[B,C])
        self.assertFalse(result["execution_authorized"])
        self.assertEqual(self.s.path.read_bytes(),before)
    def test_direct(self):self.assertEqual(checked_impact(self.s,[B])["affected"],[C])
    def test_independent(self):self.assertEqual(checked_impact(self.s,["SCALPER-BASELINE-DECISION-RESEARCH"])["affected"],[])
    def test_missing_edge(self):
        self.s.apply_work_graph_transaction(lambda g:g["dependencies"].pop())
        self.assertEqual(checked_impact(self.s,[A])["status"],"UNKNOWN")
    def test_duplicate_edge(self):
        self.s.apply_work_graph_transaction(lambda g:g["dependencies"].append(g["dependencies"][0].copy()))
        self.assertEqual(checked_impact(self.s,[A])["status"],"UNKNOWN")
    def test_extra_edge(self):
        self.s.apply_work_graph_transaction(lambda g:g["dependencies"].append(dict(from_id=C,to_id=A,relation="DEPENDS_ON",provenance=g["dependencies"][0]["provenance"])))
        self.assertEqual(checked_impact(self.s,[A])["status"],"UNKNOWN")
