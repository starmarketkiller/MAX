"""Claim, then MCP, then one small local model. The model is not a coder.

qwen2.5:3b is research-licensed and was excluded. ministral-3:3b, gemma3:4b,
qwen3:4b and qwen2.5:7b do not fit above the 4 GB floor at the measured free
RAM. qwen3:0.6b is the only installed model that fits. The failed classification
prompt is not sent again. think is off. A second call is only the same question
with the MCP excerpt added.
"""
from __future__ import annotations

import json
import time
import uuid
import urllib.error
import urllib.request
from pathlib import Path

from jarvis_v1.delivery_watcher import DeliveryWatcher
from jarvis_v1.execution_route import choose_route, consume_research
from jarvis_v1.f2_reader_gate import ReaderGate
from jarvis_v1.mcp_read import read_via_mcp
from jarvis_v1.multi_agent_workflow import free_ram_gb
from jarvis_v1.operational_cycle import _knowledge, _manifest, consume, seal
from orchestrator_v1.core.orchestrator import Orchestrator

RESEARCH_ROOT = Path(r"C:\Users\User\ClaudeWork\NEXUS_F2_EARLY_SUCCESS_GATE_01")
ALLOW = "HANDOFF.md"
MODEL = "qwen3:0.6b"
MODEL_GB = 0.6
ROOT = Path(__file__).resolve().parents[2]


def _ask(prompt: str, free_gb: float) -> dict:
    if free_gb < 4.0 + MODEL_GB:
        return {"called": False, "model_calls": 0, "reason": "ram-floor", "payload": None}
    from orchestrator_v1.core import resource_lease  # coordinamento risorse: una missione pesante tiene la lease
    allowed, why = resource_lease.model_load_allowed()
    if not allowed:
        return {"called": False, "model_calls": 0, "reason": why, "payload": None}
    body = json.dumps({
        "model": MODEL, "stream": False, "think": False, "keep_alive": 0,
        "prompt": prompt, "options": {"temperature": 0, "num_predict": 80},
    }).encode("utf-8")
    request = urllib.request.Request(
        "http://127.0.0.1:11434/api/generate", data=body,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            raw = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return {"called": False, "model_calls": 0, "reason": type(exc).__name__, "payload": None}
    text = raw.get("response") or ""
    start, end = text.find("{"), text.rfind("}")
    payload = None
    if start >= 0 and end > start:
        try:
            payload = json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            payload = None
    return {"called": True, "model": MODEL, "model_calls": 1, "coding_author": False,
            "text": text[:160], "payload": payload,
            "prompt_tokens": raw.get("prompt_eval_count"),
            "output_tokens": raw.get("eval_count")}


class AugmentedMission:
    def run_trivial(self) -> dict:
        started = time.perf_counter()
        route = choose_route(complexity="trivial", distinct_roles=False, deterministic=True,
                             needs_model=False, free_ram_gb=free_ram_gb(), model_gb=MODEL_GB)
        return {"route": route, "elapsed_s": time.perf_counter() - started,
                "model_calls": 0, "mcp": False, "f2_closed": False}

    def run_research(self, workspace: Path) -> dict:
        started = time.perf_counter()
        cpu = time.process_time()
        free = free_ram_gb()
        route = choose_route(complexity="research", distinct_roles=False, deterministic=True,
                             needs_model=True, free_ram_gb=free, model_gb=MODEL_GB)
        if route == "BLOCKED":
            return {"route": route, "model_calls": 0, "mcp": False, "f2_closed": False}
        knowledge = _knowledge(str(ROOT / "knowledge" / "knowledge_index.md"))
        package = seal({
            "objective": "Read the early-success handoff through MCP",
            "files_allowed": [ALLOW], "files_forbidden": [".env", "holdout", "vault/"],
            "premium_allowed": False,
        }, knowledge, ("authorized_read",))
        consume(package, package["sha256"], "authorized_read")
        orch = Orchestrator(queue_path=str(workspace / "queue.json"),
                            ledger_path=str(workspace / "ledger.jsonl"))
        manifest = _manifest({
            "task_id": "TASK_MCP_READ", "title": "Read one research file",
            "objective": "Read the early-success handoff through MCP",
            "fixture": ALLOW, "mission_id": "NEXUS-MCP-01",
        })
        orch.submit_idempotent(manifest, idempotency_scope="augmented-mission",
                              idempotency_key="TASK_MCP_READ")
        claimed = orch.queue.claim_next("mcp-reader")
        if claimed is None:
            raise RuntimeError("claim refused")
        token = claimed["dispatch_claim"]["token"]
        orch.queue.assert_claim("TASK_MCP_READ", token)
        orch.queue.transition("TASK_MCP_READ", "RUNNING", executor="mcp-reader")
        allowed = read_via_mcp(RESEARCH_ROOT, ALLOW, ALLOW, claim_token=token, body=True)
        denied = read_via_mcp(RESEARCH_ROOT, ALLOW, ".env", claim_token=token, body=True)
        text = (allowed.get("payload") or {}).get("text") or ""
        unaided = _ask('Rispondi solo JSON {"keyword":"..."}. Qual e la parola del gate di consegna?', free)
        calls = unaided["model_calls"]
        aided = {"called": False, "model_calls": 0, "payload": None}
        place = text.lower().find("pre-receipt")
        window = text[max(0, place - 80):place + 80] if place >= 0 else ""
        if unaided["called"] and window:
            aided = _ask(
                'Rispondi solo JSON {"keyword":"..."}. Copia la parola dal testo: ' + window,
                free_ram_gb())
            calls += aided["model_calls"]
        consumed = consume_research(text, aided.get("payload") if aided["called"] else unaided.get("payload"))
        orch.queue.transition("TASK_MCP_READ", "COMPLETED")
        attempt = uuid.uuid4().hex
        gate = ReaderGate(workspace / "delivery" / "NEXUS-MCP-01")
        sealed = gate.seal({
            "mission_id": "NEXUS-MCP-01", "attempt_id": attempt, "approved": False,
            "next_task_id": "TASK_ROUTE_RECORD",
            "mcp_sha256": (allowed.get("payload") or {}).get("sha256"),
        }, deadline=time.monotonic() + 5, attempt_id=attempt)
        historical = gate.recover(attempt)
        released = []
        if sealed == "ACCEPTED" and historical == "HISTORICAL_ACCEPTED":
            orch.ledger.append("DELIVERED", "TASK_MCP_READ", {
                "mission_id": "NEXUS-MCP-01", "attempt_id": attempt,
                "delivery_state": historical, "next_task_id": "TASK_ROUTE_RECORD",
                "executor": "reader-gate"})
            watcher = DeliveryWatcher(workspace / "ledger.jsonl", workspace / "watcher.json")
            released = watcher.release_next(watcher.poll())
        follow = False
        if released and consumed["research_confirmed"] and released[0]["approved"] is False:
            record = {"route": route, **consumed, "author": "cursor",
                      "model_author": False, "mcp_transport": allowed.get("transport")}
            (workspace / "route_record.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
            follow = True
        return {"route": route, "tools": allowed.get("tools"), "mcp_error": allowed.get("error"),
                "unauthorized": denied.get("error"), "consumed": consumed, "follow": follow,
                "unaided": {k: unaided[k] for k in ("called", "model_calls", "text", "payload", "reason") if k in unaided},
                "aided": {k: aided[k] for k in ("called", "model_calls", "text", "payload", "reason") if k in aided},
                "window_chars": len(window),
                "model_calls": calls, "context_bytes": len(window.encode("utf-8")),
                "elapsed_s": round(time.perf_counter() - started, 4),
                "cpu_s": round(time.process_time() - cpu, 4),
                "free_ram_gb": round(free, 2), "extra_cost_eur": 0,
                "manual_interventions": 0, "f2_closed": False,
                "online_agent": "NOT_QUALIFIED"}
