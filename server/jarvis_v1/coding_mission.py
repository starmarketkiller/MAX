"""Claim, then a deterministic coder, then an independent reviewer.

No local coding model is called. qwen3:0.6b is not a coding reference.
Aider is not started: the recovered virtualenv has no pyvenv.cfg and the
open-source matrix rejects it as an agent. AirLLM is not installed.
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
from jarvis_v1.f2_reader_gate import ReaderGate
from jarvis_v1.mcp_read import read_via_mcp
from jarvis_v1.multi_agent_workflow import free_ram_gb
from jarvis_v1.operational_cycle import _knowledge, _manifest, consume, knowledge_binding, seal
from jarvis_v1.external_route import choose_inference, goku_packet, vegeta_packet
from jarvis_v1.research_backlog import load_plan, receipt
from jarvis_v1.resource_plan import render_status
from jarvis_v1.reuse_decision import recorded
from orchestrator_v1.core.orchestrator import Orchestrator
from review_pipeline_v1.review_engine import _actual_verdict

SERVER = Path(__file__).resolve().parents[1]
ROOT = SERVER.parent
RELATIVE = "server/jarvis_v1/technology_status.py"
MISSION = "NEXUS-CODE-01"
NEXT = "TASK_HOLD_EVALUATED"


def _run(module: str, payload: Path, token: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SERVER)
    env["NEXUS_CLAIM_TOKEN"] = token
    return subprocess.run(
        [sys.executable, "-m", module, str(payload)], cwd=str(SERVER), env=env,
        capture_output=True, text=True, timeout=60, check=False)


class CodingMission:
    def run(self, workspace: Path, project_root: Path) -> dict:
        started = time.perf_counter()
        cpu = time.process_time()
        free = free_ram_gb()
        decision = choose_inference(free, private_payload=True)
        plan = receipt(load_plan(ROOT))
        knowledge = _knowledge(str(ROOT / "knowledge" / "knowledge_index.md"))
        package = seal({
            "objective": "Record the coding route without a local model",
            "files_allowed": [RELATIVE],
            "files_forbidden": [".env", "holdout", "vault/"],
            "premium_allowed": False,
        }, knowledge, ("reuse_gate",))
        consume(package, package["sha256"], "reuse_gate")
        attempt = uuid.uuid4().hex
        orch = Orchestrator(queue_path=str(workspace / "queue.json"),
                            ledger_path=str(workspace / "ledger.jsonl"))
        code_manifest = _manifest({
            "task_id": "TASK_STATUS", "title": "Write the technology record",
            "objective": "Record the coding route without a local model",
            "fixture": RELATIVE, "mission_id": MISSION,
        })
        orch.submit_idempotent(code_manifest, idempotency_scope="coding-mission",
                               idempotency_key="TASK_STATUS", dependencies=[])
        review_manifest = _manifest({
            "task_id": "TASK_REVIEW", "title": "Review the technology record",
            "objective": "Record the coding route without a local model",
            "fixture": RELATIVE, "mission_id": MISSION,
        })
        orch.submit_idempotent(review_manifest, idempotency_scope="coding-mission",
                               idempotency_key="TASK_REVIEW", dependencies=["TASK_STATUS"])
        claimed = orch.queue.claim_next("coding-executor")
        if claimed is None or claimed["task_id"] != "TASK_STATUS":
            raise RuntimeError("claim refused")
        token = claimed["dispatch_claim"]["token"]
        orch.queue.assert_claim("TASK_STATUS", token)
        orch.queue.transition("TASK_STATUS", "RUNNING", executor="coding-executor")
        target_dir = project_root / "server" / "jarvis_v1"
        target_dir.mkdir(parents=True, exist_ok=True)
        request = {
            "mode": "status", "project_root": str(project_root), "relative": RELATIVE,
            "files_allowed": [RELATIVE], "route": decision["route"],
            "attempt_id": attempt, "next_task_id": NEXT,
            "model": decision["model"], **knowledge_binding(knowledge),
            "groq": decision["groq"], "review_level": decision["review_level"],
            "plan_rows": plan["counts"]["rows"], "plan_rejects": plan["counts"]["REJECT"],
        }
        direct_started = time.perf_counter()
        (workspace / "direct_status.py").write_text(render_status(request), encoding="utf-8")
        direct_s = time.perf_counter() - direct_started
        payload_path = workspace / "coder.json"
        payload_path.write_text(json.dumps(request), encoding="utf-8")
        proc = _run("jarvis_v1.deterministic_coding_executor", payload_path, token)
        if proc.returncode != 0:
            orch.queue.transition("TASK_STATUS", "FAILED")
            raise RuntimeError(proc.stderr[-400:] or proc.stdout[-400:])
        orch.queue.transition("TASK_STATUS", "COMPLETED")
        coder = json.loads(proc.stdout.strip().splitlines()[-1])
        written = project_root / RELATIVE
        digest = read_via_mcp(project_root, RELATIVE, RELATIVE, claim_token=token, body=False)
        denied = read_via_mcp(project_root, RELATIVE, ".env", claim_token=token, body=False)
        local_sha = hashlib.sha256(written.read_bytes()).hexdigest()
        mcp_sha = (digest.get("payload") or {}).get("sha256")
        if mcp_sha != local_sha:
            raise RuntimeError("mcp digest mismatch")
        reviewed = orch.queue.claim_next("independent-reviewer")
        if reviewed is None or reviewed["task_id"] != "TASK_REVIEW":
            raise RuntimeError("review claim refused")
        review_token = reviewed["dispatch_claim"]["token"]
        orch.queue.assert_claim("TASK_REVIEW", review_token)
        orch.queue.transition("TASK_REVIEW", "RUNNING", executor="independent-reviewer")
        review_path = workspace / "review.json"
        review_path.write_text(json.dumps({
            "mode": "status", "path": str(written), "route": decision["route"],
            "attempt_id": attempt, "next_task_id": NEXT,
            **knowledge_binding(knowledge),
            "groq": decision["groq"], "review_level": decision["review_level"],
            "plan_rows": plan["counts"]["rows"], "plan_rejects": plan["counts"]["REJECT"],
        }), encoding="utf-8")
        review = _run("jarvis_v1.reviewer_executor", review_path, review_token)
        if review.returncode != 0:
            orch.queue.transition("TASK_REVIEW", "FAILED")
            raise RuntimeError(review.stderr[-400:] or review.stdout[-400:])
        review_payload = json.loads(review.stdout.strip().splitlines()[-1])
        verdict = _actual_verdict(lambda _ctx: review_payload, {})
        decision_name = None if verdict is None else verdict["decision"]
        orch.queue.transition("TASK_REVIEW", "COMPLETED")
        gate = ReaderGate(workspace / "delivery" / MISSION)
        sealed = gate.seal({
            "mission_id": MISSION, "attempt_id": attempt, "approved": False,
            "next_task_id": NEXT, "mcp_sha256": mcp_sha,
        }, deadline=time.monotonic() + 5, attempt_id=attempt)
        historical = gate.recover(attempt)
        released = []
        if sealed == "ACCEPTED" and historical == "HISTORICAL_ACCEPTED" and decision_name == "APPROVE":
            orch.ledger.append("DELIVERED", "TASK_STATUS", {
                "mission_id": MISSION, "attempt_id": attempt,
                "delivery_state": historical, "next_task_id": NEXT,
                "executor": "reader-gate"})
            watcher = DeliveryWatcher(workspace / "ledger.jsonl", workspace / "watcher.json")
            released = watcher.release_next(watcher.poll())
        text = written.read_text(encoding="utf-8")
        supervisor = vegeta_packet(attempt)
        engineer = goku_packet(attempt)
        return {
            "route": decision["route"], "model": decision["model"],
            "inference": decision["inference"], "groq": decision["groq"],
            "review_level": decision["review_level"],
            "vegeta_autonomous": supervisor["autonomous"],
            "goku_channel": engineer["channel"],
            "goku_autonomous": engineer["autonomous"],
            "plan_rows": plan["counts"]["rows"],
            "plan_rejects": plan["counts"]["REJECT"],
            "next_authorized": plan["next_authorized"],
            "unauthorized_held": plan["unauthorized_held"],
            "blocked": decision["blocked"], "floor_gb": decision["floor_gb"],
            "reuse": recorded(), "pids": [coder["pid"], review_payload["pid"]],
            "mcp_sha256": mcp_sha, "unauthorized": denied.get("error"),
            "verdict": decision_name, "follow": bool(released) and released[0]["approved"] is False,
            "knowledge_used": knowledge["sha256"] in text,
            "model_calls": 0, "model_author": False, "author": "deterministic",
            "context_bytes": len(text.encode("utf-8")),
            "elapsed_s": round(time.perf_counter() - started, 4),
            "direct_s": round(direct_s, 6),
            "cpu_s": round(time.process_time() - cpu, 4),
            "free_ram_gb": round(free, 2), "extra_cost_eur": 0,
            "manual_interventions": 0, "f2_closed": False,
            "online_agent": "NOT_QUALIFIED",
        }
