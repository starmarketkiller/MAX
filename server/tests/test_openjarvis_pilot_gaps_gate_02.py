"""Gate 02 / Mission B: gap found by mutation (O08) in the OpenJarvis pilot binding, plus the ProtectiveState dict-guard alignment."""
import os as _os
import sys as _sys
import unittest

import pytest as _pytest

_OJ = _os.environ.get("NEXUS_OPENJARVIS_SRC", r"C:\Users\User\ClaudeWork\NEXUS-RESEARCH\OPENJARVIS_ADAPTATION_06\upstream\src")
if _os.path.isdir(_OJ) and _OJ not in _sys.path:
    _sys.path.append(_OJ)
_pytest.importorskip("openjarvis", reason="optional pilot: OpenJarvis source not available")

import test_openjarvis_pilot_bound_tool_02 as test_bound_tool  # noqa: E402
from jarvis_v1.openjarvis_pilot.react_binding import make_agent  # noqa: E402
from jarvis_v1.protective_state import ProtectiveState  # noqa: E402


class Idle:
    def generate(self, *a, **kw):                                   # pragma: no cover - must never be reached
        raise AssertionError("an agent must not be built, let alone run, while STOP is in force")


class Tests(unittest.TestCase):
    def setUp(self):
        self.b = test_bound_tool.Tests()
        self.b.setUp()
        self.addCleanup(self.b.doCleanups)

    def test_an_agent_cannot_be_built_while_the_state_is_stop(self):
        b = self.b
        b.state.change(b.base.owner, "STOP", 2)
        with self.assertRaises(PermissionError):
            make_agent(Idle(), b.base.store, b.base.o.queue, b.state, b.root, **b.args)
        self.assertFalse((b.root / "result.txt").exists())

    def test_the_state_file_must_be_a_json_object(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / "state.json"
            state = ProtectiveState(path)
            for text in ('[]', '"RUN"', "5", "null", "true", '{"mode":"RUN","generation":1,"extra":0}'):
                path.write_text(text, encoding="utf-8")
                self.assertTrue(state.stopped(), text)
