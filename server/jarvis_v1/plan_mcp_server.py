"""Stdio MCP transport for the existing mission-plan reader.

The process speaks MCP on stdin and stdout. It does not open a port.
A connected client is not an operator: the tool reads only when the
parent process has already bound an allowlisted operator in the
environment. Tool arguments cannot supply that identity, a path, or an
approval. The call goes to mission_planner.consult_plan and does not
submit a queue task.
"""
from __future__ import annotations

import inspect
import json
import os
import re

_REQUIREMENT = re.compile(r"NEW-\d{2}")
_BOUND = "NEXUS_MCP_BOUND_OPERATOR"


def consult_plan_tool(requirement_id: str | None = None) -> str:
    """Return the verified plan summary. This is the MCP tool body."""
    from jarvis_v1.mission_planner import MANIFEST_NAME, consult_plan, production_plan_sources
    from jarvis_v1.plan_execution import CANONICAL_PLAN_ROOT
    from jarvis_v1.service import engineering_operator_trusted

    operator = os.environ.get(_BOUND, "").strip()
    if not engineering_operator_trusted(operator):
        raise _tool_error("UNAUTHORIZED")
    if requirement_id is not None and not _REQUIREMENT.fullmatch(requirement_id):
        raise _tool_error("INPUT_REJECTED")
    sources = production_plan_sources()
    root = CANONICAL_PLAN_ROOT
    manifest = root / MANIFEST_NAME
    if manifest.is_symlink() or not manifest.is_file():
        raise _tool_error("PLAN_ABSENT")
    outcome = consult_plan(root, sources, ledger=None, requirement_id=requirement_id)
    proposal = outcome.get("proposal") or {}
    payload = {
        "capability_id": "mission_plan_consult",
        "provider_id": "workflow:plan_consult",
        "transport": "mcp-stdio",
        "sdk": "mcp==2.3.0",
        "function": "jarvis_v1.mission_planner.consult_plan",
        "function_file": inspect.getfile(consult_plan),
        "operator": operator,
        "status": outcome.get("status"),
        "code": outcome.get("code"),
        "plan_state": (outcome.get("plan") or {}).get("state"),
        "proposal_count": len((outcome.get("plan") or {}).get("proposals") or []),
        "proposal": proposal.get("requirement_id"),
        "manifest_sha256": outcome.get("manifest_sha256"),
        "master_sha256": sources.expected_master_sha256,
        "report_sha256": sources.expected_report_sha256,
        "plan_rewritten": bool(outcome.get("executed")),
        "tasks_created": 0,
        "premium": 0,
        "provenance": "local_deterministic",
        "executable": False,
    }
    if outcome.get("status") != "READY" or outcome.get("executed"):
        raise _tool_error(outcome.get("code") or "STOP")
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _tool_error(code: str):
    from mcp.server.mcpserver.exceptions import ToolError
    return ToolError(code)


def build_server():
    """Build the stdio server. Calling this does not listen on a socket."""
    from mcp.server.mcpserver.server import MCPServer

    server = MCPServer(
        name="nexus-plan-consult",
        version="jv-orch-08",
        instructions="Read-only mission plan. A connection is not an authorization.",
    )

    @server.tool(
        name="consult_mission_plan",
        description="Read the server-fixed NEXUS mission plan through consult_plan. No paths, no tasks.",
        structured_output=False,
    )
    def consult_mission_plan(requirement_id: str | None = None) -> str:
        return consult_plan_tool(requirement_id)

    return server


def main() -> None:
    from jarvis_v1.service import bind_server_operator

    operator = os.environ.get(_BOUND, "").strip()
    if operator:
        bind_server_operator(operator)
    build_server().run(transport="stdio")


if __name__ == "__main__":
    main()
