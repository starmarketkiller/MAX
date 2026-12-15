import os as _os
import sys as _sys
_SERVER = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _p in (_SERVER, _os.path.join(_SERVER, 'tests'), _os.path.dirname(_SERVER)):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
import unittest,copy
from knowledge.evidence_engine import Builder
from jarvis_v1.knowledge_reuse.knowledge_gate import assess,fingerprint
class Tests(unittest.TestCase):
    def setUp(self):
        self.b=Builder()
        self.c=self.b.add("R10a","artifact_checksum_verified","artifact","fixture","fixture checksum","supported","strong","fixture","execution_integrity","artifact","fixture",source_checksum="a"*64)
        self.pin={self.c["claim_id"]:fingerprint(self.c)}
    def test_supported(self):self.assertEqual(assess([self.c],self.pin),"CANDIDATE_ONLY")
    def test_missing(self):self.assertEqual(assess([],self.pin),"REVALIDATE")
    def test_duplicate(self):self.assertEqual(assess([self.c,self.c],self.pin),"REVALIDATE")
    def test_changed(self):
        self.c["evidence_links"][0]["source_checksum"]="b"*64
        self.assertEqual(assess([self.c],self.pin),"REVALIDATE")
    def test_invalidated(self):
        self.b.add("R10b","artifact_checksum_verified","artifact","fixture","fixture checksum","invalidated","invalid","fixture","execution_integrity","artifact","fixture2")
        self.assertEqual(assess([self.c],self.pin),"BLOCKED")
    def test_conflict(self):
        self.c["evidence_status"]="conflicting"
        self.assertEqual(assess([self.c],self.pin),"BLOCKED")
    def test_partial(self):
        self.c["evidence_status"]="partially_supported"
        self.assertEqual(assess([self.c],self.pin),"REVALIDATE")
    def test_empty(self):self.assertEqual(assess([self.c],{}),"REVALIDATE")
