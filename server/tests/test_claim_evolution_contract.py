"""The claim contract decides and refuses. It does not enqueue or call a model."""
import json
from pathlib import Path

from evolution_intake import project_gaps
from jarvis_v1.claim_evolution_contract import (
    DECISION, factory_handoff, contract, tokens_interchangeable)
from jarvis_v1.mission_planner import consult_plan
from jarvis_v1.principal_admission import ACTIVE_STATES
from jarvis_v1.team_collaboration import MissionTeam, TeamExchange

ROOT = Path(__file__).resolve().parents[2]


def test_the_decision_keeps_the_claims_distinct():
    body = contract()
    assert body["decision"] == DECISION == "DISTINCT_UNDER_ONE_CONTRACT"
    assert body["unify_stores"] is False
    assert body["unify_tokens"] is False
    assert tokens_interchangeable() is False
    assert body["automatic_execution"] is False
    kinds = {row["kind"] for row in body["claims"]}
    assert kinds == {"DURABLE_DISPATCH", "BRIDGE_PICKUP"}
    durable = next(row for row in body["claims"] if row["kind"] == "DURABLE_DISPATCH")
    pickup = next(row for row in body["claims"] if row["kind"] == "BRIDGE_PICKUP")
    assert durable["mission_team"] is True
    assert pickup["mission_team"] is False
    assert pickup["identity_v2"] is False
    assert pickup["proof_task_claim"] is False
    assert pickup["bridge_scheme"] == "NEXUS-BRIDGE-2"
    assert "FINALIZING" in pickup["recovery"]
    assert "returns False while the job is FINALIZING" in pickup["revocation"]
    assert "WAITING_PROVIDER" not in ACTIVE_STATES


def test_the_manifest_matches_the_decision():
    manifest = json.loads((ROOT / "contracts" / "claim_evolution_convergence_v1.json").read_text(encoding="utf-8"))
    assert manifest["decision"] == DECISION
    assert manifest["unify_stores"] is False
    assert manifest["automatic_execution"] is False


def test_original_workflows_are_the_ones_named():
    body = contract()["recovered"]
    assert body["mission_planner"].endswith("consult_plan")
    assert consult_plan.__name__ == "consult_plan"
    assert MissionTeam.__name__ == "MissionTeam"
    assert TeamExchange.__name__ == "TeamExchange"


def test_an_evolution_draft_is_not_a_mission():
    projected = project_gaps({"work_items": [{
        "id": "WI-1", "department_id": "research", "normalized_status": "BLOCKED",
        "raw_status": "blocked", "provenance": "test"}]})
    assert projected["executable"] is False
    draft = projected["drafts"][0]
    assert draft["executable"] is False
    assert draft["state"] == "DRAFT_ONLY"
    assert draft["verification"] == "NOT_VERIFIED"
    handoff = factory_handoff(draft)
    assert handoff["accepted"] is True
    assert handoff["enqueued"] is False
    assert handoff["team_on_bridge_token"] is False
    assert handoff["next_owner_action"] == "APPROVE_DRAFT"
    assert handoff["after_waiting_provider"] == "BRIDGE_PICKUP"


def test_a_draft_cannot_verify_itself_or_skip_approval():
    refused = factory_handoff({"state": "DRAFT_ONLY", "executable": False, "verification": "VERIFIED",
                               "body": {"requires": ["HUMAN_APPROVAL"]}})
    assert refused["accepted"] is False
    assert refused["enqueued"] is False
    skipped = factory_handoff({"state": "DRAFT_ONLY", "executable": False,
                               "body": {"requires": []}})
    assert skipped["reason"] == "APPROVAL_REQUIRED"
    runnable = factory_handoff({"state": "DRAFT_ONLY", "executable": True,
                                "body": {"requires": ["HUMAN_APPROVAL"]}})
    assert runnable["reason"] == "NOT_A_DRAFT"
