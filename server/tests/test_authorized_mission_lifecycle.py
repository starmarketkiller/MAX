"""An explicit grant chains the existing workflows. No production dispatcher and no model."""
import hashlib
import json
import time
from pathlib import Path

import pytest

from evolution_intake import project_gaps
from jarvis_v1 import principal_admission as pa
from jarvis_v1 import service_delegation as sd
from jarvis_v1.authorized_mission_lifecycle import (
    inventory, issue_team_from_pickup, run_authorized, waiting_provider_context)
from jarvis_v1.mission_planner import REQUIRED_IDS, PlanSources
from jarvis_v1.protective_state import ProtectiveState
from jarvis_v1.team_collaboration import EVENT_TYPE
from orchestrator_v1.core.orchestrator import Orchestrator

MATRIX = (
    "**Matrice delle dipendenze:** senza NEW-01/04 non è serio valutare il detector; "
    "senza NEW-05/06/07 non è serio dichiarare un edge; "
    "senza NEW-02/03/08/09 nessuna demo anche se gli ingressi sono accurati; "
    "NEW-10/11/12/13 rendono osservabile, verificabile e reversibile il sistema. "
    "Nessuna nuova capacità autorizza trading reale."
)


def _master() -> str:
    rows = [
        "| ID | Priorità | Capacità da realizzare o provare esistente | Perché non basta revisionare | Evidenza di chiusura richiesta |",
        "|---|---|---|---|---|",
    ]
    for index in range(1, 15):
        rows.append(f"| NEW-{index:02d} | P0 | **Capacità {index}** | Obiettivo {index} | Criterio {index} |")
    return "\n".join([
        "**Origine e onestà epistemica:** proposte da accertare, NON constatazioni di assenza.",
        "Il gate di invio all'altra chat RESTA sospeso.",
        "controllare risorse esistenti e test prima di definire implementazione.",
        *rows, MATRIX, "",
    ])


def _sources(tmp_path):
    master = tmp_path / "master.md"
    report = tmp_path / "report.json"
    master.write_text(_master(), encoding="utf-8")
    report.write_text(json.dumps({
        "mission_id": "engineering-v100-inventory",
        "classification": {"requirements": [{
            "requirement_id": requirement_id, "documentary_rows": 1,
            "mentioned_in_sources": [], "implementation_claim": "NOT_CLAIMED",
            "verification": "NOT_VERIFIED",
        } for requirement_id in REQUIRED_IDS]},
        "observations": [{"observation_id": "symbol:EventLedger", "source_id": "abc", "kind": "observed_symbol"}],
    }), encoding="utf-8")
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    return PlanSources(master, report, digest(master), digest(report))


def _owner():
    return pa.admit_from_session(
        "synthetic", lambda _: {"sub": pa.configured_owner_user(), "jti": "lifecycle", "exp": time.time() + 300},
        kinds=["collaboration"])


def _grant(owner, mission="M1"):
    return {"approved": True, "grant_id": "grant-" + mission, "approver": owner.subject,
            "mission_id": mission, "objective": "Compare evidence"}


def _world(tmp_path, mode="RUN"):
    orch = Orchestrator(queue_path=str(tmp_path / "q.json"), ledger_path=str(tmp_path / "l.jsonl"))
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"mode": mode, "generation": 1}), encoding="utf-8")
    owner = _owner()
    return orch, owner, sd.DelegationStore(tmp_path / "delegations.json"), ProtectiveState(state)


def _run(tmp_path, **kwargs):
    orch, owner, store, protective = _world(tmp_path, kwargs.pop("mode", "RUN"))
    result = run_authorized(
        kwargs.pop("authorization", _grant(owner)), orchestrator=orch, store=store, owner=owner,
        protective=protective, plan_root=tmp_path / "plan", sources=_sources(tmp_path),
        requirement_id="NEW-01", **kwargs)
    return result, orch, owner, store


def test_the_manifest_hashes_the_implementation():
    root = Path(__file__).resolve().parents[2]
    manifest_path = root / "contracts" / "authorized_mission_lifecycle_v1.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    def lf(path):                                   # TC-06: line-ending-normalised, the pin must not depend on the checkout (CRLF vs LF)
        return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    for name, digest in manifest["files"].items():
        assert lf(root / name) == digest, name
    assert lf(manifest_path) == "abff2d9018f2719fa3ae49226eb79ba42c7667bed6956054f5417e2af5c68d2f"
    assert manifest["production_dispatcher_started"] is False
    assert manifest["remaining_owner_actions"] == ["APPROVE"]


def test_inventory_keeps_the_claim_decision():
    states = {row["component"]: row["state"] for row in inventory()}
    assert states["Mission Planner"] == "USABLE"
    assert states["Dispatcher"] == "PARTIAL"
    assert states["Claim Evolution Contract"] == "USABLE"
    assert any("DISTINCT_UNDER_ONE_CONTRACT" in row["use"] for row in inventory())


def test_a_draft_is_not_authorized(tmp_path):
    draft = project_gaps({"work_items": [{
        "id": "WI-1", "department_id": "research", "normalized_status": "BLOCKED"}]})["drafts"][0]
    result, orch, *_ = _run(tmp_path, authorization=draft)
    assert result["reason"] == "DRAFT_NOT_AUTHORIZED"
    assert result["enqueued"] is False
    assert orch.queue._load() == {}


def test_stop_blocks_before_enqueue(tmp_path):
    result, orch, *_ = _run(tmp_path, mode="STOP")
    assert result["reason"] == "STOP"
    assert result["enqueued"] is False
    assert orch.queue._load() == {}


def test_an_authorized_mission_is_claimed_once_and_not_executed(tmp_path):
    result, orch, owner, store = _run(tmp_path)
    assert result["accepted"] is True
    assert result["created"] is True
    assert result["executed"] is False
    assert result["execution_truth"] == "NOT_EXECUTED"
    assert result["result_committed"] is False
    assert result["production_dispatcher_started"] is False
    assert result["process_task_called"] is False
    assert result["plan_code"] == "PLANNED_NOT_AUTHORIZED"
    assert result["measurement"]["approval"] == "MANUAL"
    assert result["measurement"]["planner_consultation"] == "CHAINED"
    assert result["measurement"]["enqueue"] == "CHAINED"
    assert result["measurement"]["production_dispatcher_start"] == "NOT_DONE"
    record = orch.queue.get(result["task_id"])
    assert record["state"] == "QUEUED"
    assert record["result_packet"] is None
    assert record["dispatch_claim"]["owner_id"] == "authorized-lifecycle"
    messages = [e for e in orch.ledger.read_for_task(result["task_id"]) if e["event_type"] == EVENT_TYPE]
    reviews = [e for e in orch.ledger.read_for_task(result["task_id"]) if e["event_type"] == "REVIEW_COMPLETED"]
    approvals = [e for e in orch.ledger.read_for_task(result["task_id"]) if e["event_type"] == "APPROVAL_GRANTED"]
    assert len(messages) == 1 and len(reviews) == 1 and approvals == []
    assert reviews[0]["payload"]["approves"] is False
    context = waiting_provider_context(result)
    assert context["authority_transferred"] is False
    assert "token" not in json.dumps(context)
    assert "owner_only" not in context
    with pytest.raises(PermissionError):
        issue_team_from_pickup(context)
    again, *_ = _run(tmp_path)
    assert again["created"] is False
    assert again["task_id"] == result["task_id"]
    assert len([e for e in orch.ledger.read_for_task(result["task_id"]) if e["event_type"] == EVENT_TYPE]) == 1
    secret = result["owner_only"]["secrets"]["researcher"]
    sd.revoke(store, owner, next(item["delegation_id"] for item in store.load().values()
                                if item["service_id"] == "researcher"))
    with pytest.raises(pa.AdmissionDenied):
        sd.admit_from_delegation(store, secret, queue=orch.queue, kinds=["collaboration"])


def test_an_interruption_before_the_team_claims_only_once(tmp_path):
    def interrupt(_task_id):
        raise RuntimeError("interrupted")

    with pytest.raises(RuntimeError):
        _run(tmp_path, interrupt_before_team=interrupt)
    result, orch, *_ = _run(tmp_path)
    assert result["created"] is False
    assert result["executed"] is False
    assert list(orch.queue._load()) == [result["task_id"]]
    assert orch.queue.get(result["task_id"])["dispatch_attempts"] == 1
