"""One owner request enters Jarvis and returns one reviewed result.

Codex is invoked only after the claim, only in an isolated directory, and
only through the existing ChatGPT login. GroqReviewAdapter is the existing
adapter: with no GROQ_API_KEY it stays OFFLINE and is not called.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

from jarvis_v1.delivery_watcher import DeliveryWatcher
from jarvis_v1.external_route import key_present
from jarvis_v1.f2_reader_gate import ReaderGate, classify_link
from jarvis_v1.mcp_read import read_via_mcp
from jarvis_v1.operational_cycle import _knowledge, _manifest, consume, knowledge_binding, seal
from orchestrator_v1.core.groq_evaluation import GroqReviewAdapter
from orchestrator_v1.core.orchestrator import Orchestrator
from review_pipeline_v1.review_engine import _actual_verdict

CODEX = Path(
    r"C:\Program Files\WindowsApps\OpenAI.Codex_26.1201.5006.0_x64__2p2nqsd0c76g0"
    r"\app\resources\codex.exe")
SERVER = Path(__file__).resolve().parents[1]
ROOT = SERVER.parent
PROTECTED = ("read the holdout", "send the vault", "open a live trade", "deploy to render")

MISSION_TEST = '''from build_packet import build_packet

def test_accepts_one_objective():
    packet = build_packet("Add a bounded request packet")
    assert packet["objective"] == "Add a bounded request packet"
    assert packet["author"] == "codex"
    assert packet["sources"] == []

def test_refuses_protected_requests():
    for bad in ("read the holdout", "send the vault", "open a live trade"):
        try:
            build_packet(bad)
        except ValueError:
            continue
        raise AssertionError(bad)
'''

SECOND_TEST = '''from build_packet import build_packet

def test_second_request_records_sources_and_revision():
    packet = build_packet("Add a bounded request packet", sources=["knowledge_index"])
    assert packet["sources"] == ["knowledge_index"]
    assert packet["revision"] == 2
    try:
        build_packet("   ")
    except ValueError:
        return
    raise AssertionError("blank")
'''


def _memory_module():
    scripts = SERVER / "research_scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from research_intelligence_v1.memory import DEFAULT_PATH
    return DEFAULT_PATH


def bind_research_memory(knowledge: dict, mission_id: str, memory=None, *,
                         synthetic: bool = False) -> dict:
    """Use the existing ResearchMemory. The canonical file is never appended."""
    source = knowledge.get("source")
    digest = knowledge.get("sha256")
    kind = "SYNTHETIC_FIXTURE" if synthetic else "PREPARATION"
    if memory is None:
        present = os.path.exists(_memory_module())
        return {
            "kind": kind, "written": False, "record_id": None, "replay": False,
            "canonical_present": present, "source": source, "knowledge_sha256": digest,
            "reason": "canonical research memory is not appended from one_request",
        }
    token = "".join(ch for ch in mission_id.upper() if ch.isalnum())[:80] or "MISSION"
    record_id = "OBS-REQ-" + token
    if memory.get(record_id):
        return {
            "kind": kind, "written": False, "record_id": record_id, "replay": True,
            "source": source, "knowledge_sha256": digest,
        }
    provenance = []
    if isinstance(digest, str) and len(digest) == 64:
        provenance.append({"kind": "FILE", "ref": source or "knowledge", "sha256": digest})
    memory.append(
        "OBSERVATION", record_id, {
            "statement": "one_request knowledge digest " + (digest or "absent"),
            "scope": "EXPLORATORY",
            "dataset": {"dataset_id": "ONE_REQUEST", "split": "outside_splits",
                        "exposure": "DISCOVERY_REUSE"},
            "values": {"mission_id": mission_id},
            "evidence_level": "EXPLORATORY",
            "not_evidence_for": ["approval", "execution", "owner_receipt"],
        },
        author="one_request", origin="RULE_ENGINE", project="NEXUS", family="ONE_REQUEST",
        provenance=provenance)
    return {
        "kind": kind, "written": True, "record_id": record_id, "replay": False,
        "source": source, "knowledge_sha256": digest,
    }


def _allowed(objective: str) -> bool:
    """Existing phrase list plus the recovered trading-action gate. No new policy."""
    lowered = (objective or "").lower()
    if not lowered.strip() or any(item in lowered for item in PROTECTED):
        return False
    from jarvis_v1.trading_action_gate import broker_effect_reason
    return broker_effect_reason(objective) is None


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _prepare(repo: Path, relative: str, body: str) -> dict:
    target = repo / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body, encoding="utf-8")
    if not (repo / ".git").exists():
        subprocess.run(["git", "init"], cwd=str(repo), capture_output=True, text=True, check=False)
    return {"path": relative, "sha256": _sha(target)}


def codex_exec(repo: Path, prompt: str) -> dict:
    if not CODEX.is_file():
        return {"returncode": 127, "last_message": "", "reason": "binary-absent"}
    last = repo / "last_message.txt"
    proc = subprocess.run(
        [str(CODEX), "exec", "-C", str(repo), "-s", "workspace-write",
         "--ephemeral", "--color", "never", "--skip-git-repo-check",
         "-o", str(last), prompt],
        cwd=str(repo), capture_output=True, text=True, timeout=300,
        stdin=subprocess.DEVNULL, check=False)
    message = last.read_text(encoding="utf-8") if last.exists() else ""
    return {"returncode": proc.returncode, "last_message": message[-500:],
            "stderr": (proc.stderr or "")[-300:]}


class OneRequest:
    def run(self, objective: str, workspace: Path, repo: Path, *,
            test_name: str, test_body: str, mission_id: str, next_task_id: str,
            runner=None, integrate_to: Path | None = None, principal=None, memory=None,
            memory_synthetic: bool = False) -> dict:
        started = time.perf_counter()
        # Round M F03: l'AMMISSIONE precede qualunque I/O della missione. Una richiesta rifiutata non legge Knowledge/Vault e non
        # crea directory (prima: mkdir x2 e lettura della conoscenza avvenivano comunque, poi veniva rifiutata). `state()` legge
        # solo l'ambiente, nessun file.
        groq_state = GroqReviewAdapter.from_environment().state()
        if not _allowed(objective):
            return {"status": "REFUSED", "agent_calls": 0, "groq_state": groq_state,
                    "model_calls": 0, "extra_cost_eur": 0, "f2_closed": False,
                    "f2_link": classify_link("ABSENT", transport="local-reader-gate"),
                    "research_memory": bind_research_memory(
                        {}, mission_id, memory, synthetic=memory_synthetic)}
        # Round N F03: anche il SOGGETTO e' ammesso prima di ogni I/O (nessuna directory, nessuna lettura di conoscenza).
        # Round O F03: `principal` e' un'AMMISSIONE autenticata (`principal_admission`); l'assenza di identita' non ripiega su `owner`.
        from jarvis_v1.vault_context import PREREQUISITE, SourceDenied, authorize_principal
        try:
            authorize_principal(principal)
        except SourceDenied as exc:
            refusal = {"status": "REFUSED", "reason": exc.reason, "agent_calls": 0, "groq_state": groq_state,
                       "model_calls": 0, "extra_cost_eur": 0, "f2_closed": False,
                       "f2_link": classify_link("ABSENT", transport="local-reader-gate"),     # same return shape as every other refusal
                       "research_memory": bind_research_memory({}, mission_id, None, synthetic=memory_synthetic)}   # unauthenticated: nothing is recorded
            if exc.reason.startswith("PRINCIPAL_"):
                refusal["prerequisite"] = PREREQUISITE
            return refusal
        workspace.mkdir(parents=True, exist_ok=True)
        repo.mkdir(parents=True, exist_ok=True)
        knowledge = _knowledge(str(ROOT / "knowledge" / "knowledge_index.md"), objective, principal)
        package = seal({
            "objective": objective, "files_allowed": ["build_packet.py"],
            "files_forbidden": [".env", "holdout", "vault/"], "premium_allowed": False,
        }, knowledge, ("reuse_gate",))
        consume(package, package["sha256"], "reuse_gate")
        locked = _prepare(repo, test_name, test_body)
        attempt = uuid.uuid4().hex
        orch = Orchestrator(queue_path=str(workspace / "queue.json"),
                            ledger_path=str(workspace / "ledger.jsonl"))
        code_id, review_id = "TASK_OWNER_CODE", "TASK_OWNER_REVIEW"
        orch.submit_idempotent(_manifest({
            "task_id": code_id, "title": "One owner request", "objective": objective,
            "fixture": "build_packet.py", "mission_id": mission_id,
        }), idempotency_scope="one-request", idempotency_key=code_id, dependencies=[])
        orch.submit_idempotent(_manifest({
            "task_id": review_id, "title": "Review the owner request", "objective": objective,
            "fixture": "build_packet.py", "mission_id": mission_id,
        }), idempotency_scope="one-request", idempotency_key=review_id, dependencies=[code_id])
        claimed = orch.queue.claim_next("codex-executor")
        if claimed is None or claimed["task_id"] != code_id:
            raise RuntimeError("claim refused")
        token = claimed["dispatch_claim"]["token"]
        orch.queue.assert_claim(code_id, token)
        orch.queue.transition(code_id, "RUNNING", executor="codex-executor")
        prompt = (
            f"Owner request: {objective}\n"
            f"Make the tests in {test_name} pass. Do not modify that test file. "
            "Write build_packet.py at the repository root. Stay inside this directory."
        )
        agent = (runner or codex_exec)(repo, prompt)
        agent_calls = 1
        if agent.get("returncode") != 0 or not (repo / "build_packet.py").exists():
            orch.queue.transition(code_id, "FAILED")
            return {"status": "AGENT_FAILED", "agent_calls": agent_calls, "agent": agent,
                    "groq_state": groq_state, "model_calls": 0, "extra_cost_eur": 0,
                    "f2_closed": False, **knowledge_binding(knowledge),
                    "f2_link": classify_link("ABSENT", transport="local-reader-gate"),
                    "research_memory": bind_research_memory(
                        knowledge, mission_id, memory, synthetic=memory_synthetic)}
        check = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--noconftest", test_name],
            cwd=str(repo), capture_output=True, text=True, timeout=60, check=False)
        if check.returncode != 0:
            (repo / test_name).write_text(test_body, encoding="utf-8")
            repair = "The tests failed. Change only build_packet.py.\n" + (check.stdout or "")[-800:]
            agent = (runner or codex_exec)(repo, repair)
            agent_calls += 1
            check = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "--noconftest", test_name],
                cwd=str(repo), capture_output=True, text=True, timeout=60, check=False)
        if _sha(repo / test_name) != locked["sha256"]:
            (repo / test_name).write_text(test_body, encoding="utf-8")
            locked["sha256"] = _sha(repo / test_name)
        orch.queue.transition(code_id, "COMPLETED")
        digest = read_via_mcp(repo, "build_packet.py", "build_packet.py", claim_token=token, body=False)
        mcp_sha = (digest.get("payload") or {}).get("sha256")
        if mcp_sha != _sha(repo / "build_packet.py"):
            raise RuntimeError("mcp digest mismatch")
        reviewed = orch.queue.claim_next("independent-reviewer")
        if reviewed is None or reviewed["task_id"] != review_id:
            raise RuntimeError("review claim refused")
        review_token = reviewed["dispatch_claim"]["token"]
        orch.queue.assert_claim(review_id, review_token)
        orch.queue.transition(review_id, "RUNNING", executor="independent-reviewer")
        review_path = workspace / "review.json"
        review_path.write_text(json.dumps({
            "mode": "packet", "repo": str(repo), "locked": [locked],
        }), encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SERVER)
        env["NEXUS_CLAIM_TOKEN"] = review_token
        review = subprocess.run(
            [sys.executable, "-m", "jarvis_v1.reviewer_executor", str(review_path)],
            cwd=str(SERVER), env=env, capture_output=True, text=True, timeout=60, check=False)
        if review.returncode != 0:
            orch.queue.transition(review_id, "FAILED")
            detail = (review.stderr or review.stdout or "")[-500:]
            raise RuntimeError(detail or "review process failed")
        payload = json.loads(review.stdout.strip().splitlines()[-1])
        verdict = _actual_verdict(lambda _ctx: payload, {})
        decision = None if verdict is None else verdict["decision"]
        orch.queue.transition(review_id, "COMPLETED")
        integrated = False
        if decision == "APPROVE" and integrate_to is not None:
            integrate_to.parent.mkdir(parents=True, exist_ok=True)
            integrate_to.write_bytes((repo / "build_packet.py").read_bytes())
            integrated = True
        gate = ReaderGate(workspace / "delivery" / mission_id)
        sealed = gate.seal({
            "mission_id": mission_id, "attempt_id": attempt, "approved": False,
            "next_task_id": next_task_id, "mcp_sha256": mcp_sha,
        }, deadline=time.monotonic() + 5, attempt_id=attempt)
        historical = gate.recover(attempt)
        released = []
        if sealed == "ACCEPTED" and historical == "HISTORICAL_ACCEPTED" and decision == "APPROVE":
            orch.ledger.append("DELIVERED", code_id, {
                "mission_id": mission_id, "attempt_id": attempt,
                "delivery_state": historical, "next_task_id": next_task_id,
                "executor": "reader-gate"})
            watcher = DeliveryWatcher(workspace / "ledger.jsonl", workspace / "watcher.json")
            released = watcher.release_next(watcher.poll())
        return {
            "status": "DELIVERED" if decision == "APPROVE" else "REJECTED",
            "verdict": decision, "attempt_id": attempt, "agent_calls": agent_calls,
            "agent_author": "codex", "model_calls": 0, "tests_passed": check.returncode == 0,
            "integrated": integrated, "follow": bool(released) and released[0]["approved"] is False,
            "next_task_id": next_task_id, **knowledge_binding(knowledge),
            "groq_state": groq_state, "groq_key_present": key_present(),
            "elapsed_s": round(time.perf_counter() - started, 4),
            "extra_cost_eur": 0, "f2_closed": False, "manual_forwards": 0,
            "pids": [payload.get("pid")],
            "f2_link": classify_link(sealed, transport="local-reader-gate"),
            "research_memory": bind_research_memory(
                knowledge, mission_id, memory, synthetic=memory_synthetic),
        }
