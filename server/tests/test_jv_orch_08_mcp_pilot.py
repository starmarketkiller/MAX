"""JV-ORCH-08 — local stdio MCP client over the existing plan reader.

The server process is the installed MCP SDK 2.3.0. It is not a second planner.
Rollback: delete this file and server/jarvis_v1/plan_mcp_server.py, and remove
the mcp provider from capability_graph.py.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import anyio

from test_b02_jarvis_indirect_execution_boundary import _service
from jarvis_v1.capability_graph import MCP_PROVIDER_ID, MCP_SDK_VERSION, build_capability_graph
from jarvis_v1.capability_match import match_request
from jarvis_v1.plan_execution import CANONICAL_PLAN_ROOT
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / "server"
OPERATOR = "jv-orch-08"


def _params(tmp_path: Path, *, operator: str | None, bound: str | None = None):
    env = {"PYTHONPATH": str(SERVER)}
    if operator is not None:
        env["NEXUS_MISSION_OPERATORS"] = operator
        env["NEXUS_MCP_BOUND_OPERATOR"] = operator if bound is None else bound
    elif bound is not None:
        env["NEXUS_MCP_BOUND_OPERATOR"] = bound
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "jarvis_v1.plan_mcp_server"],
        env=env,
        cwd=str(tmp_path),
    )


async def _session(tmp_path: Path, *, operator: str | None, calls: list[dict], bound: str | None = None):
    async with stdio_client(_params(tmp_path, operator=operator, bound=bound)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            names = [tool.name for tool in listed.tools]
            for arguments in calls:
                result = await session.call_tool("consult_mission_plan", arguments)
                text = result.content[0].text if result.content else ""
                yield {
                    "tools": names,
                    "is_error": result.is_error,
                    "text": text,
                }


def _run(tmp_path: Path, *, operator: str | None, calls: list[dict], bound: str | None = None) -> list[dict]:
    collected = []

    async def collect():
        async for item in _session(tmp_path, operator=operator, calls=calls, bound=bound):
            collected.append(item)

    anyio.run(collect)
    return collected


def test_stdio_client_reads_the_real_plan_and_creates_no_task(tmp_path):
    manifest = CANONICAL_PLAN_ROOT / "mission_plan.json"
    before = hashlib.sha256(manifest.read_bytes()).hexdigest()
    rows = _run(tmp_path, operator=OPERATOR, calls=[{}, {"requirement_id": "NEW-01"}, {}])
    assert [row["tools"] for row in rows] == [["consult_mission_plan"]] * 3
    assert all(row["is_error"] is False for row in rows)
    first = json.loads(rows[0]["text"])
    second = json.loads(rows[1]["text"])
    third = json.loads(rows[2]["text"])
    assert first["function"] == "jarvis_v1.mission_planner.consult_plan"
    assert first["function_file"].replace("/", "\\").endswith("mission_planner.py")
    assert first["capability_id"] == "mission_plan_consult"
    assert first["provider_id"] == "workflow:plan_consult"
    assert first["transport"] == "mcp-stdio"
    assert first["sdk"] == "mcp==2.3.0"
    assert first["provenance"] == "local_deterministic"
    assert first["tasks_created"] == 0
    assert first["premium"] == 0
    assert first["plan_rewritten"] is False
    assert first["proposal_count"] == 14
    assert first["plan_state"] == "PLANNED_NOT_AUTHORIZED"
    assert first["manifest_sha256"] == before
    assert first["operator"] == OPERATOR
    assert second["proposal"] == "NEW-01"
    assert third["manifest_sha256"] == first["manifest_sha256"]
    assert hashlib.sha256(manifest.read_bytes()).hexdigest() == before
    assert list(tmp_path.rglob("task_queue_v1.json")) == []
    assert list(tmp_path.rglob("mission_plan.json")) == []
    service = _service(tmp_path / "unused-queue")
    assert service.queue.list_all() == []


def test_connection_arguments_do_not_authorize_or_select_a_path(tmp_path):
    refused = _run(tmp_path, operator=None, calls=[{}])
    assert refused[0]["is_error"] is True
    assert "UNAUTHORIZED" in refused[0]["text"]
    outsider_dir = tmp_path / "outsider"
    path_dir = tmp_path / "path"
    extra_dir = tmp_path / "extra"
    for folder in (outsider_dir, path_dir, extra_dir):
        folder.mkdir()
    outsider = _run(
        outsider_dir, operator=OPERATOR, bound="other",
        calls=[{"requirement_id": "NEW-01"}])
    assert "UNAUTHORIZED" in outsider[0]["text"]
    path = _run(path_dir, operator=OPERATOR, calls=[{"requirement_id": r"C:\outside\secret.txt"}])
    assert path[0]["is_error"] is True
    assert "INPUT_REJECTED" in path[0]["text"]
    extra = _run(extra_dir, operator=OPERATOR, calls=[{"requirement_id": "NEW-01", "approval": True}])
    body = json.loads(extra[0]["text"])
    assert extra[0]["is_error"] is False
    assert body["proposal"] == "NEW-01"
    assert body["executable"] is False
    assert body["tasks_created"] == 0
    assert "approval" not in body


def test_graph_records_the_transport_without_authorizing_it():
    graph = build_capability_graph(ROOT)
    provider = next(row for row in graph["providers"] if row["provider_id"] == MCP_PROVIDER_ID)
    assert provider["source"]["sdk"] == f"mcp=={MCP_SDK_VERSION}"
    assert provider["source"]["network"] is False
    assert provider["evidence"]["available"] is True
    assert provider["evidence"]["tested"] is True
    assert provider["execution_authorized"] is False
    assert provider["cost"]["numeric"] == "UNKNOWN"
    match = match_request(graph, "consult_plan")
    assert match["selected"]["provider_id"] == "workflow:plan_consult"
    assert match["stages"]["selectable_for_execution"] == []
    excluded = {row["provider_id"] for row in match["excluded"]}
    assert MCP_PROVIDER_ID in excluded
    source = (SERVER / "jarvis_v1" / "plan_mcp_server.py").read_text(encoding="utf-8")
    assert "streamable-http" not in source
    assert "subprocess" not in source
    assert 'transport="stdio"' in source
