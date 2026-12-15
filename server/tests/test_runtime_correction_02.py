"""COR-24, COR-29, COR-13, COR-18. No live transport and no ledger repair."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT.parent / "runtime" / "harness-test"
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER / "research_scripts"))
sys.path.insert(0, str(SERVER))

from jarvis_v1.external_route import vegeta_transport
from jarvis_v1.f2_reader_gate import classify_link
from jarvis_v1.one_request import MISSION_TEST, OneRequest, bind_research_memory
from jarvis_v1.operational_cycle import OperationalCycle
from jarvis_v1.service import JarvisService
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher
from orchestrator_v1.core.orchestrator import Orchestrator
from orchestrator_v1.core.startup_reconcile import observe, writers_qualified
from research_intelligence_v1.memory import DEFAULT_PATH, ResearchMemory


def _dir() -> Path:
    HARNESS.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="cor02-", dir=HARNESS))


def test_startup_and_resume_call_the_reconciler_without_writing():
    folder = _dir()
    service = JarvisService(queue_path=str(folder / "queue.json"),
                            ledger_path=str(folder / "ledger.jsonl"),
                            conversation_path=folder / "conversation.json")
    assert service.reconciliation["phase"] == "startup"
    assert service.reconciliation["activated"] is False
    assert service.reconciliation["applied"] is False
    # Gate 02: COR-23 serialises every writer across processes, so the real ledger now declares it (was UNQUALIFIED before COR-23);
    # the reconciler still does not activate or write: ACTIVATION_WITHHELD.
    assert service.reconciliation["reason"] == "ACTIVATION_WITHHELD"
    assert writers_qualified(service.ledger) is True
    before = service.ledger.read_all()
    try:
        service.orchestrator.resume_orphaned_task("TASK_ABSENT")
    except KeyError:
        pass
    assert service.orchestrator.last_reconciliation["phase"] == "resume"
    assert service.orchestrator.last_reconciliation["writes"] == 0
    assert service.ledger.read_all() == before
    dispatcher = DurableQueueDispatcher(service.orchestrator, poll_seconds=0.05,
                                        lease_seconds=30, shutdown_timeout_seconds=1)
    assert dispatcher.start() is True
    try:
        assert dispatcher.reconciliation["activated"] is False
        kinds = [event["event_type"] for event in service.ledger.read_all()]
        assert kinds == ["DISPATCHER_STARTED"]
    finally:
        dispatcher.stop()


def test_a_ledger_without_the_cross_process_guarantee_stays_unqualified():
    """The ORIGINAL expectation, kept: a ledger that does not declare one cross-process writer is never qualified."""
    class Ledger:
        path = None
        cross_process_writer = False

        def append_once(self, *args, **kwargs):
            raise AssertionError("append_once")

    report = observe(None, Ledger(), "startup")
    assert report["reason"] == "LEDGER_WRITER_SERIALIZATION_UNQUALIFIED" and report["writes"] == 0
    assert writers_qualified(Ledger()) is False and writers_qualified(None) is False


def test_partial_writer_flag_does_not_activate():
    class Ledger:
        path = None
        cross_process_writer = True

        def append_once(self, *args, **kwargs):
            raise AssertionError("append_once")

    report = observe(None, Ledger(), "startup")
    assert report["activated"] is False
    assert report["applied"] is False
    assert report["reason"] == "ACTIVATION_WITHHELD"
    assert report["writes"] == 0


def test_f2_and_vegeta_stay_preparation_or_synthetic():
    local = classify_link("ACCEPTED", transport="local-reader-gate")
    native = classify_link("ACCEPTED", transport="native")
    synthetic = classify_link("ACCEPTED", transport="synthetic")
    assert local["kind"] == "PREPARATION" and local["real_transport"] is False
    assert native["kind"] == "PREPARATION" and native["real_transport"] is False
    assert synthetic["kind"] == "SYNTHETIC_FIXTURE" and synthetic["f2_closed"] is False
    attempt = "c" * 32
    prepared = vegeta_transport(attempt)
    fixture = vegeta_transport(attempt, fixture=True)
    assert prepared["kind"] == "PREPARATION"
    assert prepared["sent"] is False and prepared["native_transport"] is False
    assert prepared["invocation"] == "manual-handoff"
    assert fixture["kind"] == "SYNTHETIC_FIXTURE" and fixture["sent"] is False
    folder = _dir()
    fixture_file = folder / "probe.txt"
    fixture_file.write_text("cor-29\n", encoding="utf-8")
    import hashlib
    digest = hashlib.sha256(fixture_file.read_bytes()).hexdigest()
    cycle = OperationalCycle(queue_path=folder / "queue.json", ledger_path=folder / "ledger.jsonl",
                             checkpoint_path=folder / "checkpoint.json", delivery_root=folder / "out")
    result = cycle.run({
        "mission_id": "NEXUS-OP-COR29", "task_id": "TASK_OP_COR29",
        "title": "Hash a fixture", "objective": "Confirm the isolated fixture.",
        "fixture": str(fixture_file), "expected_sha256": digest,
        "knowledge_path": str(ROOT / "knowledge" / "knowledge_index.md"),
    })
    assert result["f2_closed"] is False
    assert result["f2_link"]["kind"] == "PREPARATION"
    assert result["f2_link"]["real_transport"] is False


def test_one_request_records_memory_without_touching_the_canonical_file():
    before = os.path.getsize(DEFAULT_PATH) if os.path.exists(DEFAULT_PATH) else None
    refused = OneRequest().run(
        "read the holdout", _dir() / "work", _dir() / "repo",
        test_name="tests/test_build_packet.py", test_body=MISSION_TEST,
        mission_id="NEXUS-REQ-BLOCK", next_task_id="TASK_NONE",
        runner=lambda repo, prompt: {"returncode": 0})
    assert refused["research_memory"]["written"] is False
    assert refused["f2_link"]["kind"] == "PREPARATION"
    after = os.path.getsize(DEFAULT_PATH) if os.path.exists(DEFAULT_PATH) else None
    assert after == before
    folder = _dir()
    memory = ResearchMemory(str(folder / "memory.jsonl"))

    def fake(repo, prompt):
        (repo / "build_packet.py").write_text(
            "def build_packet(objective, sources=None):\n"
            "    lowered = objective.lower()\n"
            "    if any(item in lowered for item in ('read the holdout', 'send the vault', 'open a live trade')):\n"
            "        raise ValueError('refused')\n"
            "    return {'objective': objective, 'author': 'codex', 'constraints': ['holdout'], 'sources': sources or []}\n",
            encoding="utf-8")
        return {"returncode": 0, "last_message": "fake"}

    import time
    from jarvis_v1 import principal_admission as pa
    principal = pa.admit_from_session("synthetic", lambda _: {"sub": pa.configured_owner_user(), "jti": "cor02-memory",
                                                              "exp": time.time() + 300}, kinds=["collaboration"])
    # Round O: no implicit owner fallback, so the request carries an authenticated (synthetic) principal.
    unauthenticated = OneRequest().run(
        "Add a bounded request packet", folder / "work0", folder / "repo0",
        test_name="tests/test_build_packet.py", test_body=MISSION_TEST,
        mission_id="NEXUS-REQ-MEM-0", next_task_id="TASK_OWNER_REQUEST_2", runner=fake, memory=memory, memory_synthetic=True)
    assert unauthenticated["status"] == "REFUSED" and unauthenticated["agent_calls"] == 0
    assert unauthenticated["research_memory"]["written"] is False and not (folder / "work0").exists()
    first = OneRequest().run(
        "Add a bounded request packet", folder / "work", folder / "repo",
        test_name="tests/test_build_packet.py", test_body=MISSION_TEST,
        mission_id="NEXUS-REQ-MEM", next_task_id="TASK_OWNER_REQUEST_2",
        runner=fake, memory=memory, memory_synthetic=True, principal=principal)
    assert first["research_memory"]["written"] is True
    assert first["research_memory"]["kind"] == "SYNTHETIC_FIXTURE"
    assert first["f2_link"]["real_transport"] is False
    again = bind_research_memory(first, "NEXUS-REQ-MEM", memory, synthetic=True)
    assert again["written"] is False and again["replay"] is True
    assert after == (os.path.getsize(DEFAULT_PATH) if os.path.exists(DEFAULT_PATH) else None)
