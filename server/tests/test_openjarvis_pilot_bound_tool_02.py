import os as _os, sys as _sys
import pytest as _pytest
_OJ = _os.environ.get("NEXUS_OPENJARVIS_SRC", r"C:\Users\User\ClaudeWork\NEXUS-RESEARCH\OPENJARVIS_ADAPTATION_06\upstream\src")
if _os.path.isdir(_OJ) and _OJ not in _sys.path:
    _sys.path.append(_OJ)
_pytest.importorskip("openjarvis", reason="optional pilot: OpenJarvis source not available")
import unittest,json
from pathlib import Path
import test_openjarvis_pilot_nexus_executor_02 as test_nexus_executor
from openjarvis.core.types import ToolCall
from jarvis_v1.safety_pilot.owner_fixture import issue_fixture
from jarvis_v1.protective_state import ProtectiveState
from jarvis_v1.openjarvis_pilot.bound_tool import bound_executor
from jarvis_v1 import service_delegation as sd

class Tests(unittest.TestCase):
    def setUp(self):
        self.base=test_nexus_executor.Tests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        b=self.base
        self.root=Path(b.tmp.name)/"effects";self.root.mkdir()
        self.state=ProtectiveState(self.root/"stop.json")
        self.state.change(b.owner,"STOP",0);self.state.change(b.owner,"RUN",1)
        self.g=issue_fixture(b.store,b.owner,b.o.queue,b.tid,b.token,b"approved")
        self.args=dict(secret=self.g.secret,task_id=b.tid,tenant=b.owner.tenant_id,delegation_id=self.g.delegation_id,payload=b"approved")
        self.ex=self.new()
    def new(self):
        b=self.base
        return bound_executor(b.store,b.o.queue,self.state,self.root,**self.args)
    def call(self,args=None,ex=None):
        return (ex or self.ex).execute(ToolCall(id="1",name="nexus_fixture",arguments=json.dumps({"content":"approved"} if args is None else args)))
    def test_write_and_new_executor_replay(self):
        self.assertTrue(self.call().success)
        self.assertEqual((self.root/"result.txt").read_bytes(),b"approved")
        (self.root/"result.txt").unlink()
        self.assertFalse(self.call(ex=self.new()).success)
        self.assertFalse((self.root/"result.txt").exists())
    def test_changed_content(self):
        self.assertFalse(self.call({"content":"changed"}).success)
        self.assertFalse((self.root/"result.txt").exists())
        self.assertTrue(self.call().success)
    def test_extra_arg(self):
        self.assertFalse(self.call({"content":"approved","path":"other"}).success)
        self.assertFalse((self.root/"result.txt").exists())
    def test_persistent_stop(self):
        self.state.change(self.base.owner,"STOP",2)
        self.assertTrue(ProtectiveState(self.state.path).stopped())
        self.assertFalse(self.call().success)
        self.assertFalse((self.root/"result.txt").exists())
    def test_revocation(self):
        sd.revoke(self.base.store,self.base.owner,self.g.delegation_id)
        self.assertFalse(self.call().success)
        self.assertFalse((self.root/"result.txt").exists())
    def test_malformed_state(self):
        for raw in ('null','[]','[{}]','"RUN"','123'):
            self.state.path.write_text(raw)
            self.assertTrue(self.state.stopped())
            self.assertFalse(self.call().success)
    def test_wrong_scope(self):
        self.args["tenant"]="wrong"
        with self.assertRaises(PermissionError):self.new()
