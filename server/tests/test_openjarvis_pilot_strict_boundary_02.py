import os as _os, sys as _sys
import pytest as _pytest
_OJ = _os.environ.get("NEXUS_OPENJARVIS_SRC", r"C:\Users\User\ClaudeWork\NEXUS-RESEARCH\OPENJARVIS_ADAPTATION_06\upstream\src")
if _os.path.isdir(_OJ) and _OJ not in _sys.path:
    _sys.path.append(_OJ)
_pytest.importorskip("openjarvis", reason="optional pilot: OpenJarvis source not available")
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from openjarvis.security.boundary import BoundaryGuard,SecurityBlockError
class Scanner:
    def scan(self,text):return SimpleNamespace(findings=[1] if text=="synthetic-secret" else [])
class Broken:
    def scan(self,text):raise RuntimeError("unavailable")
class Tests(unittest.TestCase):
    def test_no_scanners(self):
        with patch.object(BoundaryGuard,"_default_scanners",return_value=[]):
            with self.assertRaises(SecurityBlockError):BoundaryGuard(mode="block",strict=True).scan_outbound("fixture","test")
    def test_disabled(self):
        with self.assertRaises(SecurityBlockError):BoundaryGuard(mode="block",strict=True,enabled=False)
    def test_warn(self):
        with self.assertRaises(SecurityBlockError):BoundaryGuard(mode="warn",strict=True)
    def test_clean(self):
        self.assertEqual(BoundaryGuard(mode="block",strict=True,scanners=[Scanner()]).scan_outbound("clean","test"),"clean")
    def test_secret(self):
        with self.assertRaises(SecurityBlockError):BoundaryGuard(mode="block",strict=True,scanners=[Scanner()]).scan_outbound("synthetic-secret","test")
    def test_broken(self):
        with self.assertRaises(SecurityBlockError):BoundaryGuard(mode="block",strict=True,scanners=[Broken()]).scan_outbound("fixture","test")
    def test_legacy(self):
        self.assertEqual(BoundaryGuard(scanners=[]).scan_outbound("fixture","test"),"fixture")
if __name__=="__main__":unittest.main(verbosity=2)
