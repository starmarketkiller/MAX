"""TC-08 / M5 - research_extraction is NOT routable through the Bridge, and the day someone makes it routable this guard demands every prerequisite at once.
Nothing here enables a path. The invariant is vacuous while the action is absent from ACTION_CAPABILITIES; the first test pins that absence (an activation
decision belongs to the owner), the second states the conjunction a future activation must satisfy, the third checks the qualified parts that already exist."""
from __future__ import annotations

import inspect
import re
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1"), str(SERVER.parent / "LocalBridge")):
    if p not in sys.path:
        sys.path.insert(0, p)

from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1  # noqa: E402
from orchestrator_v1.core.orchestrator import Orchestrator  # noqa: E402
from orchestrator_v1.core.task_queue import TaskQueue  # noqa: E402

ACTION = "research_extraction"


def test_the_action_is_not_routable_through_the_bridge_today():
    assert ACTION not in LocalAgentBridgeV1.ACTION_CAPABILITIES, "enabling this route is an owner decision: it needs the prerequisites below and an explicit activation"


def test_a_future_activation_must_satisfy_every_prerequisite_at_once():
    if ACTION not in LocalAgentBridgeV1.ACTION_CAPABILITIES:
        return                                                    # vacuously true today; the checks below bind the day it is not
    import nexus_agent_bridge
    client_source = inspect.getsource(nexus_agent_bridge.BridgeClient.__init__)
    service_source = (SERVER / "jarvis_v1" / "service.py").read_text(encoding="utf-8")
    assert ACTION in client_source, "the worker has no verifier handler for this action"
    assert re.search(r'register_local_handler\(\s*["\']%s["\']' % ACTION, service_source), "the service registers no local handler for this action"
    assert LocalAgentBridgeV1.ACTION_CAPABILITIES[ACTION] != LocalAgentBridgeV1.CAPABILITY, "a coding-capable bridge must not silently inherit research work"


def test_the_prerequisites_that_exist_today_are_the_qualified_ones_and_the_missing_ones_are_named():
    assert "receipt" in inspect.signature(TaskQueue.finalize_research_extraction).parameters       # TC07: receipt in the sealing queue write
    assert "receipt" in inspect.signature(Orchestrator.accept_local_bridge_result).parameters
    import nexus_agent_bridge
    client_source = inspect.getsource(nexus_agent_bridge.BridgeClient.__init__)
    service_source = (SERVER / "jarvis_v1" / "service.py").read_text(encoding="utf-8")
    missing = []
    if ACTION not in client_source:
        missing.append("worker verifier handler")
    if not re.search(r'register_local_handler\(\s*["\']%s["\']' % ACTION, service_source):
        missing.append("service local handler registration")
    if ACTION not in LocalAgentBridgeV1.ACTION_CAPABILITIES:
        missing.append("dedicated bridge capability")
    assert missing == ["worker verifier handler", "service local handler registration", "dedicated bridge capability"], \
        "the readiness picture changed: update the report (and re-run this guard) before anything is enabled"
