"""MCP over stdio, then a small local model, then the route record."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from jarvis_v1.augmented_mission import AugmentedMission
from jarvis_v1.execution_route import MEASURED_DIRECT_S, MEASURED_WORKFLOW_S, choose_route
from jarvis_v1.mcp_read import read_via_mcp


def test_trivial_route_stays_direct_and_skips_the_model():
    result = AugmentedMission().run_trivial()
    assert result["route"] == "DIRECT"
    assert result["mcp"] is False
    assert result["model_calls"] == 0
    assert result["elapsed_s"] < MEASURED_WORKFLOW_S
    assert MEASURED_DIRECT_S < MEASURED_WORKFLOW_S
    blocked = choose_route(complexity="coding", distinct_roles=False, deterministic=False,
                          needs_model=True, free_ram_gb=5.0, model_gb=3.0)
    assert blocked == "BLOCKED"


def test_mcp_requires_a_claim_and_rejects_an_unbound_path(tmp_path):
    with pytest.raises(PermissionError):
        read_via_mcp(tmp_path, "note.txt", "note.txt", claim_token="")
    (tmp_path / "note.txt").write_text("pre-receipt stays inside the root\n", encoding="utf-8")
    allowed = read_via_mcp(tmp_path, "note.txt", "note.txt", claim_token="claimed")
    refused = read_via_mcp(tmp_path, "note.txt", ".env", claim_token="claimed")
    assert allowed["transport"] == "mcp-stdio"
    assert "read_authorized_file" in allowed["tools"]
    assert "digest_authorized_file" in allowed["tools"]
    assert "pre-receipt" in allowed["payload"]["text"]
    assert allowed["payload"]["sha256"]
    assert refused["payload"] is None
    assert refused["error"]


def test_research_mission_uses_the_mcp_text(tmp_path):
    result = AugmentedMission().run_research(tmp_path)
    assert result["route"] == "LOCAL_AUGMENTED"
    assert result["unauthorized"]
    assert result["consumed"]["research_confirmed"] is True
    assert result["follow"] is True
    assert result["f2_closed"] is False
    record = json.loads((tmp_path / "route_record.json").read_text(encoding="utf-8"))
    assert record["author"] == "cursor"
    assert record["model_author"] is False
    assert record["mcp_transport"] == "mcp-stdio"
    out = Path(r"C:\Users\User\ClaudeWork\NEXUS_AI_DEV_ENGINE_V1\task03_metrics.json")
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
