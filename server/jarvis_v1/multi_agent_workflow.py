"""Two claimed local processes, then a watcher-released follow-up.

The queue, ledger, reader gate and reviewer stay the existing ones.
A deterministic coder is not reported as a model. One local classification
is attempted only when free RAM stays above the existing 4 GB floor plus
the 0.6B model. A failed call is not repeated.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from jarvis_v1.delivery_watcher import DeliveryWatcher
from jarvis_v1.deterministic_coding_executor import bind_attempt
from jarvis_v1.f2_reader_gate import ReaderGate
from jarvis_v1.operational_cycle import _knowledge, _manifest, consume, seal
from orchestrator_v1.core.orchestrator import Orchestrator
from review_pipeline_v1.review_engine import _actual_verdict

SERVER = Path(__file__).resolve().parents[1]
ROOT = SERVER.parent
RESEARCH = Path(r"C:\Users\User\ClaudeWork\NEXUS_F2_EARLY_SUCCESS_GATE_01\HANDOFF.md")
LOCAL_FLOOR_GB = 4.0
SMALL_MODEL_GB = 0.6


def free_ram_gb() -> float:
    class Status(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]
    status = Status()
    status.dwLength = ctypes.sizeof(Status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return 0.0
    return status.ullAvailPhys / (1024 ** 3)


def classify_once(free_gb: float) -> dict:
    if free_gb < LOCAL_FLOOR_GB + SMALL_MODEL_GB:
        return {"called": False, "model_calls": 0, "reason": "ram-floor"}
    from orchestrator_v1.core import resource_lease  # coordinamento risorse: una missione pesante tiene la lease
    allowed, why = resource_lease.model_load_allowed()
    if not allowed:
        return {"called": False, "model_calls": 0, "reason": why}
    body = json.dumps({
        "model": "qwen3:0.6b", "stream": False, "keep_alive": 0,
        "prompt": "Rispondi con una sola parola: ATTEMPT_BINDING oppure OTHER. "
                  "Il recupero storico accetta un sigillo senza confrontare l'attempt.",
        "options": {"temperature": 0, "num_predict": 24},
    }).encode("utf-8")
    request = urllib.request.Request(
        "http://127.0.0.1:11434/api/generate", data=body,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=40) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        return {"called": False, "model_calls": 0, "reason": type(exc).__name__}
    return {"called": True, "model": "qwen3:0.6b", "kind": "classification",
            "coding_author": False, "model_calls": 1,
            "text": (payload.get("response") or "")[:80],
            "prompt_tokens": payload.get("prompt_eval_count"),
            "output_tokens": payload.get("eval_count")}


class MultiAgentWorkflow:
    def __init__(self, workspace: Path):
        self.workspace = Path(workspace)
        self.orchestrator = Orchestrator(
            queue_path=str(self.workspace / "queue.json"),
            ledger_path=str(self.workspace / "ledger.jsonl"))
        self.watcher = DeliveryWatcher(
            self.workspace / "ledger.jsonl", self.workspace / "watcher.json")

    def run(self, *, mission_id: str, attempt_id: str, broken_source: Path) -> dict:
        started = time.perf_counter()
        cpu = time.process_time()
        gate = ReaderGate(self.workspace / "delivery" / mission_id)
        recovered = gate.recover(attempt_id)
        if recovered == "HISTORICAL_ACCEPTED":
            return self._finish(started, cpu, mission_id, attempt_id, recovered,
                                process_starts=0, pids=[], model={"model_calls": 0, "called": False},
                                context_bytes=0, follow=False, verdict="RECOVERED")
        knowledge = _knowledge(str(ROOT / "knowledge" / "knowledge_index.md"))
        package = seal({
            "objective": "Bind historical acceptance to the attempt",
            "files_allowed": ["bound_gate.py"],
            "files_forbidden": [".env", "holdout", "vault/"],
            "premium_allowed": False,
        }, knowledge, ("attempt_binding",))
        consumed = consume(package, package["sha256"], "attempt_binding")
        reference = time.perf_counter()
        bind_attempt(broken_source.read_text(encoding="utf-8"))
        reference_s = time.perf_counter() - reference
        context_id = self._submit("TASK_CTX_ATTEMPT", "Prepare the attempt-binding context", [])
        code_id = self._submit("TASK_CODE_ATTEMPT", "Apply the attempt-binding repair", [context_id])
        next_id = "TASK_NEXT_ATTEMPT"
        pids = []
        context_bytes = self._claimed(context_id, "context-executor", "jarvis_v1.context_executor", {
            "source": str(broken_source), "research": str(RESEARCH), "out": str(self.workspace / "context.json"),
            "objective": "Bind historical acceptance to the attempt",
            "skill": consumed["authorized_skills"][0], "constraints": consumed["constraints"],
            "files_allowed": consumed["files_allowed"],
        }, pids)
        model = classify_once(free_ram_gb())
        self._claimed(code_id, "coding-executor", "jarvis_v1.deterministic_coding_executor", {
            "mode": "bind", "project_root": str(self.workspace), "source": str(broken_source),
            "relative": "bound_gate.py", "files_allowed": ["bound_gate.py"],
        }, pids)
        self._submit("TASK_REVIEW_ATTEMPT", "Review the attempt-binding repair", [code_id])
        verdict = self._review("TASK_REVIEW_ATTEMPT", "bind", self.workspace / "bound_gate.py",
                               attempt_id, "", pids)
        if verdict != "APPROVE":
            return self._finish(started, cpu, mission_id, attempt_id, "REVIEW_FAILED",
                                process_starts=len(pids), pids=pids, model=model,
                                context_bytes=context_bytes, follow=False, verdict=verdict,
                                reference_s=reference_s)
        body = {"mission_id": mission_id, "attempt_id": attempt_id, "approved": False,
                "next_task_id": next_id, "skill": "attempt_binding"}
        sealed = gate.seal(body, deadline=time.monotonic() + 5, attempt_id=attempt_id)
        historical = gate.recover(attempt_id)
        follow = False
        if sealed == "ACCEPTED" and historical == "HISTORICAL_ACCEPTED":
            self.orchestrator.ledger.append("DELIVERED", code_id, {
                "mission_id": mission_id, "attempt_id": attempt_id,
                "delivery_state": "HISTORICAL_ACCEPTED", "next_task_id": next_id,
                "executor": "reader-gate"})
            released = self.watcher.release_next(self.watcher.poll())
            if released and released[0]["next_task_id"] == next_id and released[0]["approved"] is False:
                self._submit(next_id, "Record the authorized follow-up", [])
                self._claimed(next_id, "follow-executor", "jarvis_v1.deterministic_coding_executor", {
                    "mode": "follow", "project_root": str(self.workspace),
                    "relative": "follow_up.py", "files_allowed": ["follow_up.py"],
                    "next_task_id": next_id, "attempt_id": attempt_id,
                }, pids)
                self._submit("TASK_REVIEW_FOLLOW", "Review the follow-up", [])
                follow_verdict = self._review(
                    "TASK_REVIEW_FOLLOW", "follow", self.workspace / "follow_up.py",
                    attempt_id, next_id, pids)
                follow = follow_verdict == "APPROVE"
        context_bytes = (self.workspace / "context.json").stat().st_size
        return self._finish(started, cpu, mission_id, attempt_id, historical,
                            process_starts=len(pids), pids=pids, model=model,
                            context_bytes=context_bytes, follow=follow, verdict=verdict,
                            reference_s=reference_s, f2_closed=False)

    def _submit(self, task_id: str, objective: str, dependencies: list[str]) -> str:
        manifest = _manifest({
            "task_id": task_id, "title": task_id, "objective": objective,
            "fixture": "bound_gate.py", "mission_id": task_id,
        })
        submitted, _created = self.orchestrator.submit_idempotent(
            manifest, idempotency_scope="multi-agent-workflow", idempotency_key=task_id,
            dependencies=dependencies)
        return submitted

    def _claimed(self, task_id: str, owner: str, module: str, payload: dict, pids: list[int]) -> int:
        claimed = self.orchestrator.queue.claim_next(owner)
        if claimed is None or claimed["task_id"] != task_id:
            raise RuntimeError(f"claim refused for {task_id}")
        token = claimed["dispatch_claim"]["token"]
        self.orchestrator.queue.assert_claim(task_id, token)
        self.orchestrator.queue.transition(task_id, "RUNNING", executor=owner)
        path = self.workspace / f"{owner}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SERVER)
        env["NEXUS_CLAIM_TOKEN"] = token
        proc = subprocess.run(
            [sys.executable, "-m", module, str(path)], cwd=str(SERVER), env=env,
            capture_output=True, text=True, timeout=60, check=False)
        if proc.returncode != 0:
            self.orchestrator.queue.transition(task_id, "FAILED")
            raise RuntimeError(proc.stderr[-400:] or proc.stdout[-400:])
        self.orchestrator.queue.transition(task_id, "COMPLETED")
        info = json.loads(proc.stdout.strip().splitlines()[-1])
        pids.append(info["pid"])
        return info.get("context_bytes", 0)

    def _review(self, task_id: str, mode: str, path: Path, attempt_id: str,
               next_task_id: str, pids: list[int]) -> str:
        claimed = self.orchestrator.queue.claim_next("independent-reviewer")
        if claimed is None or claimed["task_id"] != task_id:
            return "REJECT"
        token = claimed["dispatch_claim"]["token"]
        self.orchestrator.queue.assert_claim(task_id, token)
        self.orchestrator.queue.transition(task_id, "RUNNING", executor="independent-reviewer")
        request = self.workspace / f"review-{mode}.json"
        request.write_text(json.dumps({
            "mode": mode, "path": str(path), "attempt_id": attempt_id, "next_task_id": next_task_id,
        }), encoding="utf-8")
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SERVER)
        env["NEXUS_CLAIM_TOKEN"] = token
        proc = subprocess.run(
            [sys.executable, "-m", "jarvis_v1.reviewer_executor", str(request)],
            cwd=str(SERVER), env=env, capture_output=True, text=True, timeout=60, check=False)
        if proc.returncode != 0:
            self.orchestrator.queue.transition(task_id, "FAILED")
            return "REJECT"
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        pids.append(payload["pid"])
        self.orchestrator.queue.transition(task_id, "COMPLETED")
        verdict = _actual_verdict(lambda _ctx: payload, {})
        if verdict is None:
            return "REJECT"
        return verdict["decision"]

    def _finish(self, started, cpu, mission_id, attempt_id, state, **extra) -> dict:
        model = extra.get("model") or {}
        return {"mission_id": mission_id, "attempt_id": attempt_id, "delivery_state": state,
                "executed_now": extra.get("process_starts", 0) > 0, "f2_closed": False,
                "process_starts": extra.get("process_starts", 0), "pids": extra.get("pids", []),
                "verdict": extra.get("verdict"), "follow_approved": extra.get("follow", False),
                "context_bytes": extra.get("context_bytes", 0),
                "elapsed_s": round(time.perf_counter() - started, 4),
                "cpu_s": round(time.process_time() - cpu, 4),
                "reference_s": extra.get("reference_s", 0),
                "model_calls": model.get("model_calls", 0), "model": model,
                "premium": 0, "extra_cost_eur": 0, "manual_interventions": 0,
                "mcp": "BLOCKED", "online_agent": "NOT_QUALIFIED"}
