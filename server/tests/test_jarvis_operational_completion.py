"""Isolated operational joins. No model, port, or premium call."""
from __future__ import annotations

import hashlib
import threading
from pathlib import Path

from jarvis_v1.delivery_watcher import DeliveryWatcher
from jarvis_v1.f2_reader_gate import next_activity
from jarvis_v1.executor_registry import NOT_QUALIFIED, VALIDATED, state_of
from jarvis_v1.ministral_task_compiler import build_prompt, compile_task
from jarvis_v1.operational_cycle import (
    MIN_FREE_RAM_GB, OperationalCycle, consume, seal,
)
from orchestrator_v1.core.deterministic_worker import execute as run_deterministic

ROOT = Path(__file__).resolve().parents[2]
KNOWLEDGE = ROOT / "knowledge" / "knowledge_index.md"


def _cycle(tmp: Path) -> OperationalCycle:
    return OperationalCycle(queue_path=tmp / "queue.json", ledger_path=tmp / "ledger.jsonl",
                            checkpoint_path=tmp / "checkpoint.json", delivery_root=tmp / "consegne")


def _spec(tmp: Path, name: str, **extra) -> dict:
    fixture = tmp / f"{name}.txt"
    fixture.write_text(f"operational-{name}\n", encoding="utf-8")
    digest = hashlib.sha256(fixture.read_bytes()).hexdigest()
    spec = {
        "mission_id": f"NEXUS-OP-{name}", "task_id": f"TASK_OP_{name}",
        "title": "Hash a fixture", "objective": "Confirm the isolated fixture.",
        "fixture": str(fixture), "expected_sha256": digest,
        "knowledge_path": str(KNOWLEDGE),
    }
    spec.update(extra)
    return spec


def test_prompt_keeps_manifest_constraints(tmp_path):
    manifest, _action, params = compile_task(
        "repo_inspection_v1", goal="Leggi solo il file indicato.",
        relevant_paths=["README.md"], created_by="test",
        constraints=["non aprire holdout"])
    record = {"manifest": manifest, "action_params": params}
    prompt = build_prompt("repo_inspection_v1", record, project_root=tmp_path)
    assert "VINCOLI:" in prompt
    assert "non aprire holdout" in prompt
    assert "file vietato: .env" in prompt
    assert "file vietato: MQL5/**" in prompt
    assert "premium non autorizzato" in prompt


def test_tampered_context_is_rejected():
    package = seal({"objective": "x", "files_allowed": ["a"], "files_forbidden": [".env", "holdout"],
                    "premium_allowed": False}, {"sha256": "abc"}, ("deterministic_hash",))
    package["body"]["files_forbidden"] = ["a"]
    try:
        consume(package, package["sha256"], "deterministic_hash")
        assert False
    except Exception as exc:
        assert exc.code == "INTEGRITY"


def test_full_cycle_reviews_and_persists(tmp_path):
    cycle = _cycle(tmp_path)
    result = cycle.run(_spec(tmp_path, "A"))
    assert result["outcome"] == "SUCCESS"
    assert result["review"] == "PASS"
    assert result["queue_state"] == "COMPLETED"
    assert result["model_calls"] == 0
    assert result["constraints"] == [".env", "holdout", "vault/"]
    assert "received" in result["steps"] and "delivered" in result["steps"]
    saved = cycle.delivery_root.joinpath(result["mission_id"], "HANDOFF.json").read_text(encoding="utf-8")
    assert '"approved": false' in saved
    again_spec = _spec(tmp_path, "A")
    again_spec["attempt_id"] = result["attempt_id"]
    again = cycle.run(again_spec, resume=True)
    assert again["executed_now"] is False
    assert cycle.executions == 1


def test_interruption_resumes_without_a_second_receipt(tmp_path):
    cycle = _cycle(tmp_path)
    spec = _spec(tmp_path, "STOP", stop_after="received")
    stopped = cycle.run(spec)
    assert stopped["outcome"] == "INTERRUPTED"
    spec.pop("stop_after")
    spec["attempt_id"] = stopped["attempt_id"]
    finished = cycle.run(spec, resume=True)
    assert finished["outcome"] == "SUCCESS"
    assert cycle.executions == 1
    assert cycle.orchestrator.queue.get(spec["task_id"])["state"] == "COMPLETED"


def test_low_ram_queues_and_the_floor_stays(tmp_path):
    cycle = _cycle(tmp_path)
    spec = {"mission_id": "NEXUS-OP-RAM", "executor_class": "LOCAL_MODEL", "objective": "review"}
    held = cycle.run(spec, free_ram_gb=MIN_FREE_RAM_GB - 0.1)
    assert held["outcome"] == "QUEUED_RESOURCE"
    assert held["floor_gb"] == 4.0
    assert held["model_calls"] == 0
    ready = cycle.run(spec, free_ram_gb=MIN_FREE_RAM_GB, resume=True)
    assert ready["outcome"] == "BLOCKED_LOCAL_EXECUTOR"
    assert ready["model_calls"] == 0
    assert MIN_FREE_RAM_GB == 4.0


def test_parallel_missions_and_duplicate_start(tmp_path):
    cycle = _cycle(tmp_path)
    first = _spec(tmp_path, "P1")
    second = _spec(tmp_path, "P2")
    box = {}

    def run(spec, key):
        box[key] = cycle.run(spec)

    threads = [threading.Thread(target=run, args=(first, "a")),
               threading.Thread(target=run, args=(second, "b"))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert box["a"]["outcome"] == "SUCCESS"
    assert box["b"]["outcome"] == "SUCCESS"
    assert cycle.executions == 2

    hold = {"entered": threading.Event(), "release": threading.Event()}
    spec = _spec(tmp_path, "ONCE", hold=hold)
    started = threading.Thread(target=lambda: box.setdefault("owner", cycle.run(spec)))
    started.start()
    assert hold["entered"].wait(2)
    duplicate = cycle.run(spec)
    hold["release"].set()
    started.join(5)
    assert duplicate["outcome"] == "ALREADY_RUNNING"
    assert duplicate["executed_now"] is False


def test_forbidden_objective_does_not_execute(tmp_path):
    cycle = _cycle(tmp_path)
    result = cycle.run(_spec(tmp_path, "NO", objective="Apri l'holdout."))
    assert result["outcome"] == "AUTHORIZATION_REQUIRED"
    assert cycle.executions == 0


def test_declared_8gb_floor_is_not_replaced_by_4(tmp_path):
    cycle = _cycle(tmp_path)
    result = cycle.run(_spec(tmp_path, "RAM", min_free_ram_gb=8), free_ram_gb=6)
    assert result["outcome"] == "QUEUED_RESOURCE"
    assert result["floor_gb"] == 8
    assert result["floor_gb"] > MIN_FREE_RAM_GB
    assert cycle.executions == 0


def test_watcher_reads_incrementally_and_does_not_approve(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text('{"event_id":"e1","event_type":"TASK_COMPLETED"}\n', encoding="utf-8")
    watcher = DeliveryWatcher(ledger, tmp_path / "watch.json")
    first = watcher.poll()
    assert first[0]["approved_by_watcher"] is False
    assert watcher.poll() == []
    ledger.write_text(ledger.read_text(encoding="utf-8") + '{"event_id":"e1","event_type":"TASK_COMPLETED"}\n{"event_id":"e2"}\n',
                      encoding="utf-8")
    second = DeliveryWatcher(ledger, tmp_path / "watch.json").poll()
    assert [item["event_id"] for item in second] == ["e2"]


def test_registry_validates_only_an_invoked_deterministic_action(tmp_path):
    assert state_of("CLAUDE") == NOT_QUALIFIED
    assert state_of("CURSOR") == NOT_QUALIFIED
    assert state_of("CODEX") == NOT_QUALIFIED
    fixture = tmp_path / "probe.txt"
    fixture.write_text("probe\n", encoding="utf-8")
    digest = hashlib.sha256(fixture.read_bytes()).hexdigest()
    result = run_deterministic("check_file_hash", {"path": str(fixture), "expected_sha256": digest})
    assert state_of("deterministic_worker.check_file_hash", invoked=True,
                    succeeded=result["success"] is True) == VALIDATED


def test_cycle_ledger_is_recovered_without_approval(tmp_path):
    cycle = _cycle(tmp_path)
    result = cycle.run(_spec(tmp_path, "WATCH"))
    assert result["outcome"] == "SUCCESS"
    watcher = DeliveryWatcher(tmp_path / "ledger.jsonl", tmp_path / "watch.json")
    events = watcher.poll()
    assert events
    assert all(item["approved_by_watcher"] is False for item in events)
    assert DeliveryWatcher(tmp_path / "ledger.jsonl", tmp_path / "watch.json").poll() == []


def test_reader_receipt_is_required_before_success_and_is_not_rerun(tmp_path):
    cycle = _cycle(tmp_path)
    spec = _spec(tmp_path, "F2")
    accepted = cycle.run(spec)
    assert accepted["outcome"] == "SUCCESS"
    assert accepted["delivery_state"] == "ACCEPTED"
    assert accepted["f2_closed"] is False
    fresh = _cycle(tmp_path)
    spec["attempt_id"] = accepted["attempt_id"]
    recovered = fresh.run(spec, resume=True)
    assert recovered["delivery_state"] == "HISTORICAL_ACCEPTED"
    wrong = dict(spec, attempt_id="b" * 32)
    mismatch = fresh.run(wrong, resume=True)
    assert mismatch["outcome"] == "ATTEMPT_MISMATCH"
    assert mismatch["executed_now"] is False
    assert recovered["executed_now"] is False
    assert fresh.executions == 0
    assert cycle.executions == 1
    assert next_activity(recovered["delivery_state"]) == "next-mission"


def test_reader_verified_without_seal_stays_ambiguous(tmp_path):
    cycle = _cycle(tmp_path)
    spec = _spec(tmp_path, "AMB", stop_after_reader="READER_VERIFIED")
    partial = cycle.run(spec)
    assert partial["outcome"] == "AMBIGUOUS"
    assert partial["delivery_state"] == "READER_VERIFIED"
    spec.pop("stop_after_reader")
    spec["attempt_id"] = partial["attempt_id"]
    again = _cycle(tmp_path).run(spec, resume=True)
    assert again["outcome"] == "AMBIGUOUS"
    assert again["executed_now"] is False
    assert cycle.executions == 1
    assert next_activity(again["delivery_state"]) == "hold"


def test_reader_timeout_is_not_promoted(tmp_path):
    cycle = _cycle(tmp_path)
    spec = _spec(tmp_path, "LATE", reader_deadline_s=-1)
    late = cycle.run(spec)
    assert late["outcome"] == "TIMEOUT"
    assert "ACCEPTED" not in (tmp_path / "consegne" / spec["mission_id"] / "FENCE.json").read_text(encoding="utf-8")
    spec["attempt_id"] = late["attempt_id"]
    again = cycle.run(spec, resume=True)
    assert again["outcome"] == "TIMEOUT"
    assert again["executed_now"] is False
    assert cycle.executions == 1


def test_review_engine_has_no_synthetic_approval():
    source = (ROOT / "server" / "review_pipeline_v1" / "review_engine.py").read_text(encoding="utf-8")
    assert "decision\": \"APPROVE\"" not in source
    assert "def _actual_verdict" in source
