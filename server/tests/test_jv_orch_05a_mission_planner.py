"""JV-ORCH-05A — read-only plan for NEW-01..NEW-14.

The plan is a manifest. It does not enter the executable queue.
Rollback: delete this file and server/jarvis_v1/mission_planner.py, then remove
the plan branch from mission_control.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from test_b02_jarvis_indirect_execution_boundary import _message, _service
from jarvis_v1.mission_planner import (
    REQUIRED_IDS, build_plan, parse_dependency_groups, PlanSources, production_plan_sources)
from jarvis_v1.service import bind_server_operator, reset_server_operator

MATRIX = (
    "**Matrice delle dipendenze:** senza NEW-01/04 non è serio valutare il detector; "
    "senza NEW-05/06/07 non è serio dichiarare un edge; "
    "senza NEW-02/03/08/09 nessuna demo anche se gli ingressi sono accurati; "
    "NEW-10/11/12/13 rendono osservabile, verificabile e reversibile il sistema. "
    "Nessuna nuova capacità autorizza trading reale."
)


@pytest.fixture(autouse=True)
def _closed_world(monkeypatch):
    monkeypatch.delenv("NEXUS_MISSION_OPERATORS", raising=False)
    monkeypatch.setenv("NEXUS_ADMIN_USER", "admin")
    from jarvis_v1.service import _server_operator
    _server_operator.set(None)

    def _boom(*_args, **_kwargs):
        raise AssertionError("external execution is forbidden")

    monkeypatch.setattr("core.ollama_worker.call_local_model", _boom)
    monkeypatch.setattr("urllib.request.urlopen", _boom)


def _master_text(drop=None) -> str:
    rows = [
        "| ID | Priorità | Capacità da realizzare o provare esistente | Perché non basta revisionare | Evidenza di chiusura richiesta |",
        "|---|---|---|---|---|",
    ]
    for index in range(1, 15):
        if drop == f"NEW-{index:02d}":
            continue
        component = " `bar_timestamp`" if index == 4 else ""
        if index == 9:
            component = " `OrderCheck`"
        rows.append(
            f"| NEW-{index:02d} | P0 | **Capacità {index}** | Obiettivo {index}{component} | Criterio {index} |")
    return "\n".join([
        "**Origine e onestà epistemica:** proposte da accertare, NON constatazioni di assenza.",
        "Il gate di invio all'altra chat RESTA sospeso.",
        "controllare risorse esistenti e test prima di definire implementazione.",
        *rows,
        MATRIX,
        "",
    ])


def _inventory() -> dict:
    return {
        "mission_id": "engineering-v100-inventory",
        "classification": {"requirements": [{
            "requirement_id": requirement_id,
            "documentary_rows": 1,
            "mentioned_in_sources": [],
            "implementation_claim": "NOT_CLAIMED",
            "verification": "NOT_VERIFIED",
        } for requirement_id in REQUIRED_IDS]},
        "observations": [{
            "observation_id": "symbol:EventLedger",
            "source_id": "abc",
            "kind": "observed_symbol",
        }],
    }


def _sources(tmp_path: Path, master_text: str | None = None, inventory: dict | None = None,
             master_expected: str | None = None) -> PlanSources:
    folder = tmp_path / "sources"
    folder.mkdir(parents=True, exist_ok=True)
    master = folder / "master.md"
    report = folder / "report.json"
    master.write_bytes((master_text if master_text is not None else _master_text()).encode("utf-8"))
    report.write_bytes(json.dumps(inventory if inventory is not None else _inventory(),
                                  ensure_ascii=False, sort_keys=True).encode("utf-8"))
    return PlanSources(
        master=master, report=report,
        expected_master_sha256=master_expected or hashlib.sha256(master.read_bytes()).hexdigest(),
        expected_report_sha256=hashlib.sha256(report.read_bytes()).hexdigest(),
    )


def _open(service, text="/mission plan", user="admin", **kwargs):
    token = bind_server_operator(user)
    try:
        return service.handle(_message(text, user=user, **kwargs))
    finally:
        reset_server_operator(token)


def test_dependency_groups_follow_the_source_sentence_only():
    groups = parse_dependency_groups(MATRIX)
    members = [item["members"] for item in groups]
    assert ["NEW-01", "NEW-04"] in members
    assert ["NEW-05", "NEW-06", "NEW-07"] in members
    assert ["NEW-02", "NEW-03", "NEW-08", "NEW-09"] in members
    assert ["NEW-10", "NEW-11", "NEW-12", "NEW-13"] in members
    assert all(item["depends_on_edges"] == [] for item in groups)
    plan = build_plan(_master_text(), _inventory(), "a" * 64, "b" * 64)
    by_id = {item["requirement_id"]: item for item in plan["proposals"]}
    assert by_id["NEW-01"]["depends_on_requirements"] == []
    assert by_id["NEW-04"]["depends_on_requirements"] == []
    assert by_id["NEW-14"]["dependency_status"] == "UNKNOWN"
    assert by_id["NEW-14"]["depends_on_requirements"] == []
    assert all(item["evidence_group"] == 4 for item in plan["proposals"])
    assert all(item["code_writing_task"] is False for item in plan["proposals"])
    assert all(item["state"] == "PLANNED_NOT_AUTHORIZED" for item in plan["proposals"])
    blob = json.dumps(plan)
    assert "NOT_IMPLEMENTED" not in blob
    assert "symbol:EventLedger" not in json.dumps(by_id["NEW-10"])
    assert plan["unmapped_symbol_observations"][0]["mapped_to_requirement"] is False
    assert "bar_timestamp" in by_id["NEW-04"]["cited_components"]
    assert "OrderCheck" in by_id["NEW-09"]["cited_components"]
    assert by_id["NEW-03"]["cited_components"] == []


def test_plan_is_consultable_and_not_executable(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", "admin")
    sources = _sources(tmp_path)
    outside = tmp_path / "secret.txt"
    outside.write_text("CANARY-OUTSIDE", encoding="utf-8")
    service = _service(tmp_path)
    service._mission_plan_sources = sources
    first = _open(service, message_id="plan", metadata={
        "approval": True, "execution_budget": 99, "allowlist": [str(outside)],
        "state": "AUTHORIZED"})
    assert first["status"] == "PLANNED_NOT_AUTHORIZED"
    assert first["details"]["executable"] is False
    assert first["details"]["repository_analysis"] is False
    assert first["details"]["execution_budget"] == 0
    assert first["details"]["executed_this_request"] is True
    assert len(first["details"]["proposals"]) == 14
    assert service.queue.list_all() == []
    assert "CANARY-OUTSIDE" not in json.dumps(first)
    manifest = tmp_path / "engineering_mission_plan" / "mission_plan.json"
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    assert first["details"]["manifest_sha256"] == digest
    stored = json.loads(manifest.read_text(encoding="utf-8"))
    assert stored["executable"] is False
    assert stored["state"] == "PLANNED_NOT_AUTHORIZED"
    created = [row for row in service.ledger.read_all() if row["event_type"] == "TASK_CREATED"]
    assert created == []
    tools = [row for row in service.ledger.read_all() if row["event_type"] == "TOOL_USED"]
    assert len(tools) == 1
    assert tools[0]["payload"]["executable"] is False
    second = _open(service, message_id="again")
    assert second["details"]["executed_this_request"] is False
    assert second["details"]["manifest_sha256"] == digest
    assert hashlib.sha256(manifest.read_bytes()).hexdigest() == digest
    assert len([row for row in service.ledger.read_all() if row["event_type"] == "TOOL_USED"]) == 1
    one = _open(service, text="/mission plan NEW-01", message_id="one")
    assert one["details"]["proposal"]["requirement_id"] == "NEW-01"
    assert one["details"]["proposal"]["executable"] is False
    assert one["details"]["executed_this_request"] is False


def test_bad_digest_missing_file_and_unknown_id_stop(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", "admin")
    sources = _sources(tmp_path, master_expected="0" * 64)
    service = _service(tmp_path)
    service._mission_plan_sources = sources
    mismatch = _open(service, message_id="bad")
    assert mismatch["details"]["code"] == "DIGEST_MISMATCH"
    assert not (tmp_path / "engineering_mission_plan" / "mission_plan.json").exists()
    assert service.queue.list_all() == []

    absent = _service(tmp_path / "absent")
    absent._mission_plan_sources = PlanSources(
        master=tmp_path / "missing.md", report=tmp_path / "missing.json",
        expected_master_sha256="a" * 64, expected_report_sha256="b" * 64)
    stopped = _open(absent, message_id="absent")
    assert stopped["details"]["code"] == "DOCUMENT_ABSENT"
    assert absent.queue.list_all() == []

    unknown = _service(tmp_path / "unknown")
    unknown._mission_plan_sources = _sources(tmp_path / "unknown-src")
    refused = _open(unknown, text="/mission plan NEW-99", message_id="unknown")
    assert refused["details"]["code"] == "UNKNOWN_REQUIREMENT"
    assert unknown._mission_plan_sources.byte_reads == []
    assert not (tmp_path / "unknown" / "engineering_mission_plan").exists()


def test_incomplete_requirement_set_does_not_invent_rows(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", "admin")
    sources = _sources(tmp_path, master_text=_master_text(drop="NEW-14"))
    service = _service(tmp_path)
    service._mission_plan_sources = sources
    response = _open(service)
    assert response["details"]["code"] == "REQUIREMENT_SET_MISMATCH"
    assert service.queue.list_all() == []
    assert not (tmp_path / "engineering_mission_plan" / "mission_plan.json").exists()


def test_external_path_symlink_and_metadata_do_not_escalate(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", "admin")
    sources = _sources(tmp_path)
    marked = tmp_path / "linked.md"
    marked.write_text("CANARY-LINK", encoding="utf-8")
    real = Path.is_symlink

    def _marked(self):
        if self == marked:
            return True
        return real(self)

    monkeypatch.setattr(Path, "is_symlink", _marked)
    from jarvis_v1.mission_planner import _load_exact
    data, code = _load_exact(marked, "f" * 64, [])
    assert data is None and code == "PATH_DENIED"
    service = _service(tmp_path)
    service._mission_plan_sources = sources
    response = _open(service, text="/mission plan C:\\outside\\secret.txt", metadata={
        "approval": True, "master_path": str(marked)})
    assert response["status"] == "REJECTED"
    assert service.queue.list_all() == []
    assert sources.byte_reads == []
    assert "CANARY-LINK" not in json.dumps(response)


def test_untrusted_admin_cannot_plan(tmp_path):
    service = _service(tmp_path)
    service._mission_plan_sources = _sources(tmp_path)
    bare = service.handle(_message("/mission plan", user="admin", metadata={"approval": True}))
    assert bare["details"]["code"] == "UNAUTHORIZED"
    assert service.queue.list_all() == []
    token = bind_server_operator("admin")
    try:
        bound = service.handle(_message("/mission plan", user="admin", message_id="b"))
    finally:
        reset_server_operator(token)
    assert bound["details"]["code"] == "UNAUTHORIZED"
    assert service._mission_plan_sources.byte_reads == []


def test_changed_master_does_not_replace_the_plan(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", "admin")
    sources = _sources(tmp_path)
    service = _service(tmp_path)
    service._mission_plan_sources = sources
    _open(service, message_id="first")
    manifest = tmp_path / "engineering_mission_plan" / "mission_plan.json"
    before = manifest.read_bytes()
    sources.master.write_bytes(b"changed\n")
    response = _open(service, message_id="second")
    assert response["details"]["code"] == "DIGEST_MISMATCH"
    assert manifest.read_bytes() == before
    assert service.queue.list_all() == []


def test_fixture_command_is_unchanged(tmp_path):
    service = _service(tmp_path)
    response = service.handle(_message("/mission fixture", user="admin"))
    assert response["details"]["provenance"] == "offline_fake"
    assert response["details"]["repository_analysis"] is False


def test_planner_does_not_spawn_or_open_a_broker(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", "admin")
    service = _service(tmp_path)
    service._mission_plan_sources = _sources(tmp_path)

    def _spawn(*_args, **_kwargs):
        raise AssertionError("process spawn")

    monkeypatch.setattr("subprocess.run", _spawn)
    response = _open(service, text="/mission plan deploy", message_id="deploy")
    assert response["status"] == "REJECTED"
    assert service.queue.list_all() == []
    planned = _open(service, message_id="ok")
    assert planned["details"]["executable"] is False
    assert planned["details"]["filesystem_isolation"]["complete_filesystem_isolation"] == "NOT_DEMONSTRATED"


def test_canonical_documents_match_and_classify_as_insufficient():
    sources = production_plan_sources()
    master = sources.master.read_bytes()
    report = sources.report.read_bytes()
    assert hashlib.sha256(master).hexdigest() == sources.expected_master_sha256
    assert hashlib.sha256(report).hexdigest() == sources.expected_report_sha256
    plan = build_plan(master.decode("utf-8"), json.loads(report.decode("utf-8")),
                      sources.expected_master_sha256, sources.expected_report_sha256)
    assert [item["requirement_id"] for item in plan["proposals"]] == list(REQUIRED_IDS)
    assert {item["evidence_group_label"] for item in plan["proposals"]} == {"INSUFFICIENT_INFORMATION"}
    assert "NOT_IMPLEMENTED" not in json.dumps(plan)
    new_04 = next(item for item in plan["proposals"] if item["requirement_id"] == "NEW-04")
    assert "bar_timestamp" in new_04["cited_components"]
    assert new_04["acceptance_criteria"] != "UNKNOWN"
    assert plan["dependency_groups"]
