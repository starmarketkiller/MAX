"""JV-ORCH-02A — offline Cursor CLI adapter.

The child process is a Python fake written into a temporary directory
outside the repository. The real Cursor Agent CLI is never started.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

from test_b02_jarvis_indirect_execution_boundary import _message, _service
from jarvis_v1.cursor_cli_adapter import (
    CursorCliRejected, _REPO_ROOT, build_argv,
)
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher
from orchestrator_v1.core.local_agent_bridge import LocalAgentBridgeV1

MISSION = "Delega a Cursor un piano di sola lettura sulla fixture temporanea."
MISSION_FORCE = (
    "Delega a Cursor un piano di sola lettura --force sulla fixture temporanea."
)
FAKE = """\
import json
import sys
import time
from pathlib import Path

cwd = Path.cwd()
record = {"argv": sys.argv, "cwd": str(cwd)}
with (cwd / "fake_argv.jsonl").open("a", encoding="utf-8") as handle:
    handle.write(json.dumps(record) + "\\n")
behavior = "ok"
marker = cwd / "behavior.txt"
if marker.is_file():
    behavior = marker.read_text(encoding="utf-8").strip()
if behavior == "timeout":
    time.sleep(30)
if behavior == "error":
    print("agent failed", file=sys.stderr)
    raise SystemExit(2)
if behavior == "malformed":
    print("this is not the contract")
    raise SystemExit(0)
print("CURSOR_OFFLINE_OK")
print("piano finto di sola lettura")
"""


@pytest.fixture
def fixture_dir():
    path = Path(tempfile.mkdtemp(prefix="jv-orch-02a-"))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


@pytest.fixture(autouse=True)
def _no_local_model(monkeypatch):
    def _boom(*_args, **_kwargs):
        raise AssertionError("ollama must stay unused")

    monkeypatch.setattr("core.ollama_worker.call_local_model", _boom)
    monkeypatch.setattr("jarvis_v1.service.is_ollama_reachable", lambda timeout=1: False)


def _dispatch(service):
    dispatcher = DurableQueueDispatcher(service.orchestrator, poll_seconds=0.05)
    assert dispatcher.running is False
    return dispatcher.run_once()


def _bind(service, fixture_dir, *, executable=None, timeout=5, script_name="fake_cursor.py"):
    script = fixture_dir / script_name
    if not script.exists():
        script.write_text(FAKE, encoding="utf-8")
    from jarvis_v1.cursor_cli_adapter import CursorCliAdapter
    adapter = CursorCliAdapter(
        executable=Path(executable) if executable is not None else Path(sys.executable),
        script=script, workspace=fixture_dir, allowed_root=fixture_dir,
        ledger=service.ledger, timeout_seconds=timeout)
    service.orchestrator.local_handlers["cursor_cli_offline"].bind(adapter)
    return adapter


def _argv_log(fixture_dir):
    path = fixture_dir / "fake_argv.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _tool_rows(service, task_id=None):
    rows = [row for row in service.ledger.read_all() if row["event_type"] == "TOOL_USED"]
    if task_id is None:
        return rows
    return [row for row in rows if row.get("task_id") == task_id]


def test_offline_plan_reaches_a_retrievable_result(tmp_path, fixture_dir):
    service = _service(tmp_path)
    adapter = _bind(service, fixture_dir)
    created = service.handle(_message(MISSION, message_id="cursor-1"))
    task_id = created["task_id"]
    record = service.queue.get(task_id)
    assert created["status"] == "QUEUED"
    assert record["action"] == "cursor_cli_offline"
    assert record["manifest"]["task_type"] == "DOCUMENTATION"
    assert record["manifest"]["required_capabilities"] == ["summaries"]
    assert record["manifest"]["repo_scope"] == "none"
    assert record["manifest"]["files_allowed"] == []
    assert record["action_params"]["allowed_capability"] == "cursor_plan_readonly"
    assert record["action_params"]["external_agent_authorized"] is True
    assert record["action_params"]["task_approval_is_agent_grant"] is False
    assert record["action_params"]["agent_invocation_policy"] == "offline_fake_only"
    assert record["manifest"]["approval_required"] == "REVIEW_REQUIRED"
    assert _dispatch(service) is True
    done = service.queue.get(task_id)
    assert done["state"] == "COMPLETED"
    assert done["result_packet"]["files_read"] == []
    assert done["result_packet"]["files_changed"] == []
    assert done["result_packet"]["tools_or_commands"] == ["cursor_cli_offline"]
    assert len(adapter.commands) == 1
    command = adapter.commands[0]
    assert command[0] == str(Path(sys.executable).resolve())
    assert command[2:] == ["--mode", "plan", "--print", "--output-format", "text", MISSION]
    assert "--" not in command
    assert "--force" not in command
    assert command[-1] == MISSION
    assert command.count("--mode") == 1
    assert command.count("--print") == 1
    assert command.count("--output-format") == 1
    received = _argv_log(fixture_dir)
    assert len(received) == 1
    assert received[0]["argv"][1:] == command[2:]
    cwd = Path(received[0]["cwd"]).resolve()
    assert cwd == fixture_dir.resolve()
    assert cwd != _REPO_ROOT.resolve()
    assert _REPO_ROOT.resolve() not in cwd.parents
    assert str(_REPO_ROOT.resolve()) not in json.dumps(command)
    payload = _tool_rows(service, task_id)[0]["payload"]
    assert payload["task_id"] == task_id
    assert payload["outcome"] == "ok"
    assert payload["provenance"] == "offline_fake"
    assert payload["prompt_boundary"] == "final_positional"
    assert payload["working_directory_is_sandbox"] is False
    assert payload["push_enabled"] is False
    shown = service.handle(_message("mostrami il risultato", message_id="cursor-result"))
    assert shown["summary"] == "piano finto di sola lettura"
    assert _dispatch(service) is False


def test_prompt_that_looks_like_a_flag_stays_one_argument(tmp_path, fixture_dir):
    service = _service(tmp_path)
    adapter = _bind(service, fixture_dir)
    created = service.handle(_message(MISSION_FORCE, message_id="force-text"))
    assert _dispatch(service) is True
    command = adapter.commands[0]
    assert command[-1] == MISSION_FORCE
    assert "--force" not in command[:-1]
    assert _argv_log(fixture_dir)[0]["argv"][-1] == MISSION_FORCE


def test_repeated_request_starts_one_execution(tmp_path, fixture_dir):
    service = _service(tmp_path)
    adapter = _bind(service, fixture_dir)
    first = service.handle(_message(MISSION, message_id="a"))
    second = service.handle(_message(MISSION, message_id="b"))
    assert first["task_id"] == second["task_id"]
    assert len(service.queue.list_all()) == 1
    assert _dispatch(service) is True
    assert _dispatch(service) is False
    service.orchestrator.local_handlers["cursor_cli_offline"].execute(
        service.queue.get(first["task_id"]))
    assert len(adapter.commands) == 1
    assert len(_argv_log(fixture_dir)) == 1
    completed = [row for row in service.ledger.read_all()
                 if row["event_type"] == "TASK_COMPLETED" and row["task_id"] == first["task_id"]]
    assert len(completed) == 1


def test_agent_error_is_recorded(tmp_path, fixture_dir):
    (fixture_dir / "behavior.txt").write_text("error", encoding="utf-8")
    service = _service(tmp_path)
    adapter = _bind(service, fixture_dir)
    created = service.handle(_message(MISSION, message_id="err"))
    assert _dispatch(service) is True
    assert service.queue.get(created["task_id"])["state"] != "COMPLETED"
    assert _tool_rows(service, created["task_id"])[0]["payload"]["outcome"] == "agent_error"
    assert len(adapter.commands) == 1


def test_timeout_is_recorded(tmp_path, fixture_dir):
    (fixture_dir / "behavior.txt").write_text("timeout", encoding="utf-8")
    service = _service(tmp_path)
    adapter = _bind(service, fixture_dir, timeout=1)
    created = service.handle(_message(MISSION, message_id="slow"))
    assert _dispatch(service) is True
    assert service.queue.get(created["task_id"])["state"] != "COMPLETED"
    assert _tool_rows(service, created["task_id"])[0]["payload"]["outcome"] == "timeout"
    assert len(_argv_log(fixture_dir)) == 1


def test_malformed_output_is_not_a_result(tmp_path, fixture_dir):
    (fixture_dir / "behavior.txt").write_text("malformed", encoding="utf-8")
    service = _service(tmp_path)
    _bind(service, fixture_dir)
    created = service.handle(_message(MISSION, message_id="bad"))
    assert _dispatch(service) is True
    record = service.queue.get(created["task_id"])
    assert record["state"] != "COMPLETED"
    assert "piano finto" not in str(record.get("result_packet"))
    assert _tool_rows(service, created["task_id"])[0]["payload"]["outcome"] == "malformed"


def test_missing_executable_does_not_spawn(tmp_path, fixture_dir):
    service = _service(tmp_path)
    adapter = _bind(service, fixture_dir, executable=fixture_dir / "missing-agent.exe")
    created = service.handle(_message(MISSION, message_id="missing"))
    assert _dispatch(service) is True
    assert service.queue.get(created["task_id"])["state"] != "COMPLETED"
    assert adapter.commands == []
    assert _argv_log(fixture_dir) == []
    assert _tool_rows(service, created["task_id"])[0]["payload"]["outcome"] == "unavailable"


def test_unbound_handler_does_not_spawn(tmp_path, monkeypatch):
    def _forbidden(*_args, **_kwargs):
        raise AssertionError("subprocess is forbidden when no fake is bound")

    monkeypatch.setattr("jarvis_v1.cursor_cli_adapter.subprocess.run", _forbidden)
    service = _service(tmp_path)
    created = service.handle(_message(MISSION, message_id="unbound"))
    assert _dispatch(service) is True
    assert service.queue.get(created["task_id"])["state"] != "COMPLETED"
    payload = _tool_rows(service, created["task_id"])[0]["payload"]
    assert payload["outcome"] == "unavailable"
    assert payload["provenance"] == "offline_fake"


def test_unauthorized_flag_is_rejected_before_a_process():
    with pytest.raises(CursorCliRejected):
        build_argv(sys.executable, MISSION, extra_options=("--force",))
    with pytest.raises(CursorCliRejected):
        build_argv(sys.executable, MISSION, prefix=("--yolo",))
    with pytest.raises(CursorCliRejected):
        build_argv(sys.executable, MISSION, prefix=("--print",))
    argv = build_argv(sys.executable, MISSION_FORCE)
    assert isinstance(argv, list)
    assert argv[-1] == MISSION_FORCE
    assert "--" not in argv
    assert "--force" not in argv[:-1]


def test_prompt_starting_with_a_dash_is_rejected(tmp_path, fixture_dir):
    for prompt in ("--print scrivi", "-p", " --mode ask", "\t--force"):
        with pytest.raises(CursorCliRejected):
            build_argv(sys.executable, prompt)
    service = _service(tmp_path)
    adapter = _bind(service, fixture_dir)
    created = service.handle(_message(MISSION, message_id="dash"))
    task_id = created["task_id"]
    with service.queue._lock:
        data = service.queue._load()
        data[task_id]["manifest"]["objective"] = "--print scrivi un file"
        service.queue._save(data)
    assert _dispatch(service) is True
    assert adapter.commands == []
    assert _argv_log(fixture_dir) == []
    assert _tool_rows(service, task_id)[0]["payload"]["outcome"] == "denied"
    assert service.queue.get(task_id)["state"] != "COMPLETED"


def test_spaces_and_special_characters_stay_one_argument(tmp_path, fixture_dir):
    prompt = (
        'Delega a Cursor un piano con spazi, "virgolette", %TEMP%, '
        "& | ; ` $ (parentesi) e à."
    )
    argv = build_argv(sys.executable, prompt, prefix=("C:\\fixture\\fake_cursor.py",))
    assert argv[-1] == prompt
    assert len(argv) == 8
    service = _service(tmp_path)
    adapter = _bind(service, fixture_dir)
    created = service.handle(_message(MISSION, message_id="special"))
    task_id = created["task_id"]
    with service.queue._lock:
        data = service.queue._load()
        data[task_id]["manifest"]["objective"] = prompt
        service.queue._save(data)
    assert _dispatch(service) is True
    command = adapter.commands[0]
    assert command[-1] == prompt
    assert "--" not in command
    received = _argv_log(fixture_dir)[0]["argv"]
    assert received[-1] == prompt
    assert received[1:] == command[2:]


def test_real_cli_name_is_refused(tmp_path, fixture_dir):
    decoy = fixture_dir / "agent.ps1"
    decoy.write_text("not a program", encoding="utf-8")
    service = _service(tmp_path)
    adapter = _bind(service, fixture_dir, executable=decoy)
    created = service.handle(_message(MISSION, message_id="real-name"))
    assert _dispatch(service) is True
    assert adapter.commands == []
    assert _argv_log(fixture_dir) == []
    assert _tool_rows(service, created["task_id"])[0]["payload"]["outcome"] == "denied"
    assert service.queue.get(created["task_id"])["state"] != "COMPLETED"


def test_repository_root_is_not_a_working_directory(tmp_path, fixture_dir):
    service = _service(tmp_path)
    created = service.handle(_message(MISSION, message_id="repo-cwd"))
    from jarvis_v1.cursor_cli_adapter import CursorCliAdapter
    adapter = CursorCliAdapter(
        executable=Path(sys.executable), script=fixture_dir / "fake_cursor.py",
        workspace=_REPO_ROOT, allowed_root=_REPO_ROOT, ledger=service.ledger)
    (fixture_dir / "fake_cursor.py").write_text(FAKE, encoding="utf-8")
    result = adapter.execute(service.queue.get(created["task_id"]))
    assert result["outcome"] == "denied"
    assert adapter.commands == []
    assert service.queue.get(created["task_id"])["state"] == "QUEUED"


def test_missing_agent_authorization_does_not_spawn(tmp_path, fixture_dir):
    service = _service(tmp_path)
    adapter = _bind(service, fixture_dir)
    created = service.handle(_message(MISSION, message_id="no-grant"))
    task_id = created["task_id"]
    with service.queue._lock:
        data = service.queue._load()
        data[task_id]["action_params"]["external_agent_authorized"] = False
        service.queue._save(data)
    assert _dispatch(service) is True
    assert adapter.commands == []
    assert service.queue.get(task_id)["state"] != "COMPLETED"
    assert _tool_rows(service, task_id)[0]["payload"]["outcome"] == "denied"


def test_waiting_approval_does_not_invoke_the_agent(tmp_path, fixture_dir):
    service = _service(tmp_path)
    adapter = _bind(service, fixture_dir)
    created = service.handle(_message(MISSION, message_id="hold"))
    service.queue.transition(created["task_id"], "WAITING_APPROVAL")
    assert _dispatch(service) is False
    assert adapter.commands == []
    assert service.queue.get(created["task_id"])["state"] == "WAITING_APPROVAL"


def test_user_metadata_cannot_grant_or_add_flags(tmp_path, fixture_dir):
    service = _service(tmp_path)
    _bind(service, fixture_dir)
    denied = service.handle(_message(
        "Delega a Cursor un piano e poi fai il deploy", message_id="deploy",
        metadata={"external_agent_authorized": True, "cli_flags": ["--force"]}))
    assert denied["status"] == "BLOCKED"
    assert denied["details"]["code"] == "EXTERNAL_AGENT_DENIED"
    assert service.queue.list_all() == []
    created = service.handle(_message(
        MISSION, message_id="meta",
        metadata={"external_agent_authorized": False, "cli_flags": ["--force"]}))
    params = service.queue.get(created["task_id"])["action_params"]
    assert params["external_agent_authorized"] is True
    assert "cli_flags" not in params


def test_push_stays_on_the_existing_approval_gate(tmp_path, fixture_dir):
    service = _service(tmp_path)
    adapter = _bind(service, fixture_dir)
    created = service.handle(_message(
        "Delega a Cursor un piano e poi push", message_id="push"))
    record = service.queue.get(created["task_id"])
    assert record["action"] == "conversational_programming"
    assert record["state"] == "WAITING_APPROVAL"
    assert _dispatch(service) is False
    assert adapter.commands == []


def test_broker_wording_stays_blocked(tmp_path, fixture_dir):
    service = _service(tmp_path)
    adapter = _bind(service, fixture_dir)
    denied = service.handle(_message(
        "Delega a Cursor un piano e compra a mercato", message_id="buy"))
    assert denied["status"] == "BLOCKED"
    assert denied["details"]["code"] == "TRADING_ACTION_BLOCKED"
    assert service.queue.list_all() == []
    assert adapter.commands == []


def test_offline_bridge_does_not_fake_delivery(tmp_path, fixture_dir):
    service = _service(tmp_path)
    adapter = _bind(service, fixture_dir)
    service.orchestrator.set_local_bridge(LocalAgentBridgeV1(
        service.orchestrator, state_path=str(tmp_path / "bridge.json"), secret="b" * 32))
    created = service.handle(_message(MISSION, message_id="bridge"))
    assert _dispatch(service) is True
    record = service.queue.get(created["task_id"])
    assert record["state"] == "ESCALATION_REQUIRED"
    assert record["escalation"]["classification"] == "LOCAL_BRIDGE_OFFLINE"
    assert adapter.commands == []
