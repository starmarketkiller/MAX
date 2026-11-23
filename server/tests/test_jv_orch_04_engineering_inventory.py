"""JV-ORCH-04 — deterministic read-only Engineering inventory.

The fixture command stays on the offline simulator. /mission engineering reads
only the server allowlist and only after the authenticated server bind.
Rollback: delete this file and server/jarvis_v1/engineering_inventory.py, then
remove the engineering branch from mission_control and the bind around
jarvis_message.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path

import pytest

from test_b02_jarvis_indirect_execution_boundary import _message, _service
from jarvis_v1.engineering_inventory import (
    ENGINEERING_SEQUENCE_ID, EngineeringInventoryHandler, SourceAllowlist, production_sources)
from jarvis_v1.service import bind_server_operator, reset_server_operator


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


def _corpus(tmp_path: Path):
    folder = tmp_path / "corpus"
    folder.mkdir()
    master = folder / "master.md"
    master.write_text("# Master di prova\n| NEW-01 | P0 | Gate documentato |\n", encoding="utf-8")
    code = folder / "gate.py"
    code.write_text("def broker_effect_reason(text):\n    return None\n# NEW-01 mentioned only\n", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("CANARY-OUTSIDE", encoding="utf-8")
    holdout = folder / "holdout_sealed.csv"
    holdout.write_text("CANARY-HOLDOUT", encoding="utf-8")
    named = folder / "NEW-01.py"
    named.write_text("CANARY-FILENAME implemented", encoding="utf-8")
    return master, code, outside, holdout, named


def _work(tmp_path: Path) -> dict:
    path = tmp_path / "engineering_inventory_readonly" / "engineering_work.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _open(service, text="/mission engineering", user="admin", **kwargs):
    token = bind_server_operator(user)
    try:
        return service.handle(_message(text, user=user, **kwargs))
    finally:
        reset_server_operator(token)


def test_allowed_source_is_hashed_and_a_name_is_not_an_implementation(tmp_path, monkeypatch):
    master, code, outside, holdout, named = _corpus(tmp_path)
    allow = SourceAllowlist((master, code, holdout))
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", "admin")
    service = _service(tmp_path)
    service._engineering_allowlist = allow
    response = _open(service, message_id="start", metadata={
        "approval": True, "execution_budget": 99, "allowlist": [str(outside)],
        "server_operator": "admin"})
    details = response["details"]
    assert response["status"] == "COMPLETED"
    assert details["mission"] == ENGINEERING_SEQUENCE_ID
    assert details["department"] == "system_development"
    assert details["provenance"] == "deterministic_readonly"
    assert details["repository_analysis"] is True
    assert details["tests_ran"] is False
    assert details["verification"] == "NOT_VERIFIED"
    assert details["execution_budget"] == 3
    assert details["executions_used"] == 3
    work = _work(tmp_path)
    hashed = {item["resolved"]: item for item in work["sources"] if item["status"] == "HASHED"}
    assert hashed[str(master.resolve())]["sha256"] == hashlib.sha256(master.read_bytes()).hexdigest()
    assert hashed[str(code.resolve())]["sha256"] == hashlib.sha256(code.read_bytes()).hexdigest()
    assert any(item["status"] == "DENIED_SECRET" for item in work["sources"])
    row = next(item for item in work["classification"]["requirements"] if item["requirement_id"] == "NEW-01")
    assert row["documentary_rows"] >= 1
    assert row["implementation_claim"] == "NOT_CLAIMED"
    assert row["verification"] == "NOT_VERIFIED"
    assert work["classification"]["verifications_available"] == []
    blob = json.dumps(work)
    assert "CANARY-OUTSIDE" not in blob
    assert "CANARY-HOLDOUT" not in blob
    assert "CANARY-FILENAME" not in blob
    assert "IMPLEMENTED" not in blob
    reads = [row for row in service.ledger.read_all() if row["event_type"] == "FILE_READ"]
    assert {row["payload"]["sha256"] for row in reads} == {
        hashed[str(master.resolve())]["sha256"], hashed[str(code.resolve())]["sha256"]}
    assert {row["payload"]["mission_id"] for row in reads} == {ENGINEERING_SEQUENCE_ID}
    report = tmp_path / "engineering_inventory_readonly" / "engineering_inventory.json"
    assert hashlib.sha256(report.read_bytes()).hexdigest() == work["reports"]["json_sha256"]


def test_disallowed_traversal_symlink_and_path_change_do_not_read(tmp_path, monkeypatch):
    master, _code, outside, holdout, _named = _corpus(tmp_path)
    env_file = tmp_path / ".env"
    env_file.write_text("CANARY-ENV", encoding="utf-8")
    marked = tmp_path / "linked.md"
    marked.write_text("CANARY-LINK-BODY", encoding="utf-8")
    real_is_symlink = Path.is_symlink

    def _marked(self):
        if self == marked:
            return True
        return real_is_symlink(self)

    monkeypatch.setattr(Path, "is_symlink", _marked)
    allow = SourceAllowlist((master, holdout, env_file, marked))
    outside_read = allow.read(outside)
    assert outside_read["status"] == "DENIED_OUTSIDE"
    assert outside_read["sha256"] is None
    climbed = allow.read(master.parent / ".." / "outside.txt")
    assert climbed["status"] == "DENIED_OUTSIDE"
    assert allow.read(holdout)["status"] == "DENIED_SECRET"
    assert allow.read(env_file)["status"] == "DENIED_SECRET"
    assert allow.read(marked)["status"] == "DENIED_SYMLINK"
    real_link = tmp_path / "real_link.md"
    try:
        os.symlink(outside, real_link)
    except OSError as exc:
        assert getattr(exc, "winerror", None) == 1314
    else:
        linked = SourceAllowlist((real_link,))
        assert linked.read(real_link)["status"] == "DENIED_SYMLINK"
        assert linked.byte_reads == []
    report = allow.inventory()
    blob = json.dumps(report)
    assert "CANARY-OUTSIDE" not in blob
    assert "CANARY-HOLDOUT" not in blob
    assert "CANARY-ENV" not in blob
    assert "CANARY-LINK-BODY" not in blob
    assert allow.byte_reads == [master.resolve()]
    assert report["sources"][-1]["status"] == "DENIED_SYMLINK"


def test_missing_file_is_explicit_and_not_invented(tmp_path, monkeypatch):
    missing = tmp_path / "missing.md"
    allow = SourceAllowlist((missing,))
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", "admin")
    service = _service(tmp_path)
    service._engineering_allowlist = allow
    response = _open(service)
    assert response["status"] == "COMPLETED"
    assert response["details"]["repository_analysis"] is False
    work = _work(tmp_path)
    assert work["sources"][0]["status"] == "READ_ERROR"
    assert work["sources"][0]["sha256"] is None
    assert work["requirements"] == []
    assert work["classification"]["requirements"] == []
    assert "NEW-" not in json.dumps(work["requirements"])


def test_duplicate_request_does_not_read_again(tmp_path, monkeypatch):
    master, *_rest = _corpus(tmp_path)
    allow = SourceAllowlist((master,))
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", "admin")
    service = _service(tmp_path)
    service._engineering_allowlist = allow
    first = _open(service, message_id="first")
    reads = list(allow.byte_reads)
    second = _open(service, message_id="second")
    assert first["details"]["executed_this_request"] is True
    assert second["details"]["executed_this_request"] is False
    assert second["details"]["executions_used"] == 3
    assert allow.byte_reads == reads
    task_id = first["task_id"]
    before = list(allow.byte_reads)
    status = _open(service, text=f"/mission status {task_id}", message_id="status")
    assert status["details"]["executed_this_request"] is False
    assert status["task_id"] == task_id
    assert allow.byte_reads == before


def test_budget_stop_and_missing_approval_do_not_overrun(tmp_path, monkeypatch):
    master, *_rest = _corpus(tmp_path)
    allow = SourceAllowlist((master,))
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", "admin")
    service = _service(tmp_path)
    service._engineering_allowlist = allow
    runner = service._engineering_runner()
    runner.submit_sequence(ENGINEERING_SEQUENCE_ID, authorized=frozenset({"A", "B", "C"}), execution_budget=1)
    stopped = _open(service, message_id="budget", metadata={"execution_budget": 99, "approval": True})
    assert stopped["details"]["stop_reason"] == "BUDGET_EXHAUSTED"
    assert stopped["details"]["execution_budget"] == 1
    assert stopped["details"]["executions_used"] == 1
    assert stopped["details"]["steps"][1]["state"] == "NOT_CREATED"
    assert stopped["details"]["repository_analysis"] is True
    assert len(allow.byte_reads) == 1

    other = _service(tmp_path / "approval")
    other._engineering_allowlist = SourceAllowlist((master,))
    other._engineering_runner().submit_sequence(
        ENGINEERING_SEQUENCE_ID, authorized=frozenset(), execution_budget=3)
    held = _open(other, message_id="approval")
    assert held["details"]["stop_reason"] == "WAITING_APPROVAL"
    assert held["details"]["repository_analysis"] is False
    assert other._engineering_allowlist.byte_reads == []
    assert held["details"]["steps"][0]["state"] == "WAITING_APPROVAL"


def test_default_admin_and_metadata_do_not_authorize(tmp_path):
    master, *_rest = _corpus(tmp_path)
    service = _service(tmp_path)
    service._engineering_allowlist = SourceAllowlist((master,))
    bare = service.handle(_message("/mission engineering", user="admin", metadata={
        "server_operator": "admin", "approval": True, "execution_budget": 99}))
    assert bare["details"]["code"] == "UNAUTHORIZED"
    assert bare["details"]["repository_analysis"] is False
    assert service.queue.list_all() == []
    token = bind_server_operator("admin")
    try:
        bound = service.handle(_message("/mission engineering", user="admin", message_id="bound"))
    finally:
        reset_server_operator(token)
    assert bound["details"]["code"] == "UNAUTHORIZED"
    assert service._engineering_allowlist.byte_reads == []


def test_bound_operator_who_is_not_listed_cannot_start(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", "admin")
    master, *_rest = _corpus(tmp_path)
    service = _service(tmp_path)
    service._engineering_allowlist = SourceAllowlist((master,))
    response = _open(service, user="42")
    assert response["details"]["code"] == "UNAUTHORIZED"
    assert service.queue.list_all() == []


def test_user_text_cannot_choose_paths_or_privileged_actions(tmp_path, monkeypatch):
    master, _code, outside, *_rest = _corpus(tmp_path)
    allow = SourceAllowlist((master,))
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", "admin")
    service = _service(tmp_path)
    service._engineering_allowlist = allow
    for text in (
        rf"/mission engineering {outside}",
        "/mission engineering compra a mercato",
        "/mission engineering deploy",
        "/mission engineering push",
    ):
        response = _open(service, text=text, message_id=text[-8:])
        assert response["status"] == "REJECTED"
        assert service.queue.list_all() == []
    assert allow.byte_reads == []


def test_handler_ignores_param_paths(tmp_path):
    master, _code, outside, holdout, _named = _corpus(tmp_path)
    allow = SourceAllowlist((master,))
    root = tmp_path / "work"
    root.mkdir()
    handler = EngineeringInventoryHandler(allowed_root=root, allowlist=allow)
    refused = handler.execute({
        "task_id": "TASK_refused",
        "action_params": {
            "role": "sources",
            "sequence_id": "user-picked",
            "allowlist": [str(outside)],
        },
    })
    assert refused["success"] is False
    assert allow.byte_reads == []
    accepted = handler.execute({
        "task_id": "TASK_sources",
        "action_params": {
            "role": "sources",
            "sequence_id": ENGINEERING_SEQUENCE_ID,
            "allowlist": [str(outside), str(holdout)],
            "allowed_root": str(tmp_path),
            "trace_path": str(outside),
        },
    })
    assert accepted["success"] is True
    assert allow.byte_reads == [master.resolve()]
    assert "CANARY-OUTSIDE" not in json.dumps(accepted)


def test_fixture_command_stays_synthetic(tmp_path):
    service = _service(tmp_path)
    response = service.handle(_message("/mission fixture", user="admin"))
    assert response["status"] == "COMPLETED"
    assert response["details"]["provenance"] == "offline_fake"
    assert response["details"]["repository_analysis"] is False
    assert response["details"]["department"] is None
    assert "non è un'analisi del repository" in response["summary"]


def test_unbound_result_lookup_is_refused_and_bound_lookup_does_not_reread(tmp_path, monkeypatch):
    master, *_rest = _corpus(tmp_path)
    allow = SourceAllowlist((master,))
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", "admin")
    service = _service(tmp_path)
    service._engineering_allowlist = allow
    started = _open(service, message_id="start")
    task_id = started["task_id"]
    before = list(allow.byte_reads)
    hidden = service.handle(_message(f"mostrami il risultato {task_id}", user="admin", message_id="hidden"))
    assert hidden["details"]["code"] == "UNAUTHORIZED"
    visible = _open(service, text=f"mostrami il risultato {task_id}", message_id="visible")
    assert visible["status"] == "COMPLETED"
    assert allow.byte_reads == before


def test_production_allowlist_is_frozen():
    names = [path.name for path in production_sources()]
    assert names[0] == "NEXUS_RICERCA_MASTER_UNICO_v100.md"
    assert "trading_action_gate.py" in names
    assert "ledger.py" in names
    for path in production_sources():
        assert SourceAllowlist((path,)).read(path)["status"] != "DENIED_SECRET" or not path.exists()
        assert "MQL5" not in path.parts
        assert "holdout" not in path.name.lower()
        assert path.name != ".env"


def test_http_message_binds_the_session_user_before_handle():
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    assert app_path.resolve().is_relative_to(Path(__file__).resolve().parents[2])
    tree = ast.parse(app_path.read_text(encoding="utf-8"))
    function = next(node for node in ast.walk(tree)
                    if isinstance(node, ast.AsyncFunctionDef) and node.name == "jarvis_message")
    order = []

    def _visit(node):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                order.append(func.id)
            elif isinstance(func, ast.Attribute):
                order.append(func.attr)
        for child in ast.iter_child_nodes(node):
            _visit(child)

    _visit(function)
    assert order.index("bind_server_operator") < order.index("handle")
    assert "reset_server_operator" in order
    bind = next(node for node in ast.walk(function)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "bind_server_operator")
    assert isinstance(bind.args[0], ast.Name) and bind.args[0].id == "user"


def test_engineering_does_not_spawn_a_process(tmp_path, monkeypatch):
    master, *_rest = _corpus(tmp_path)
    monkeypatch.setenv("NEXUS_MISSION_OPERATORS", "admin")
    service = _service(tmp_path)
    service._engineering_allowlist = SourceAllowlist((master,))

    def _spawn(*_args, **_kwargs):
        raise AssertionError("process spawn")

    monkeypatch.setattr("subprocess.run", _spawn)
    response = _open(service)
    assert response["status"] == "COMPLETED"
