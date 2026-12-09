"""Cross-process claims around the existing TaskQueue.

The production TaskQueue module is not edited. The lock and the sidecar live
beside the fixture and are the candidate, not the production dispatcher.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from jarvis_v1.dispatch.agent_protocol import artifact_digest
from jarvis_v1.dispatch.desktop_adapter import DesktopDispatchAdapter
from jarvis_v1.dispatch.file_lock import ProcessLock


class ConcurrentClaims:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.adapter = DesktopDispatchAdapter(self.root)
        self.sidecar_path = self.root / "leases.json"
        self.lock = ProcessLock(self.root / "adapter.lock")

    def create(self, task_id: str, *, key: str, capabilities: list[str]):
        with self.lock:
            side = self._load()
            if key in side.get("idempotency", {}):
                return {"ok": True, "created": False, "task_id": side["idempotency"][key]}
            created = self.adapter.create_request(
                task_id, "task sintetica", explicit=True, requested_capabilities=capabilities)
            if not created["ok"]:
                return created
            self.adapter.approve(task_id, explicit=True)
            side.setdefault("idempotency", {})[key] = task_id
            self._save(side)
            return {"ok": True, "created": True, "task_id": task_id,
                    "capabilities": ["synthetic_noop"]}

    def claim(self, owner: str, *, lease_s: float = 30):
        with self.lock:
            self.reconcile_unlocked()
            record = self.adapter.claim(owner)
            if not record:
                return {"ok": False, "claimed": False}
            side = self._load()
            side.setdefault("leases", {})[record["task_id"]] = {
                "owner": owner,
                "token": record["dispatch_claim"]["token"],
                "beat": time.time(),
                "lease_s": lease_s,
                "promoted": False,
            }
            self._save(side)
            self.adapter.queue.transition(record["task_id"], "RUNNING", executor=owner)
            return {"ok": True, "claimed": True, "task_id": record["task_id"],
                    "token": record["dispatch_claim"]["token"]}

    def heartbeat(self, task_id: str, token: str):
        with self.lock:
            side = self._load()
            lease = side.get("leases", {}).get(task_id)
            if not lease or lease.get("token") != token:
                return {"ok": False, "error": "lease_mismatch"}
            lease["beat"] = time.time()
            self._save(side)
            return {"ok": True}

    def reject(self, task_id: str):
        with self.lock:
            side = self._load()
            lease = side.setdefault("leases", {}).setdefault(task_id, {})
            lease["rejected"] = True
            state = self.adapter.queue.get(task_id)["state"]
            if state == "RUNNING":
                self.adapter.queue.transition(task_id, "ESCALATION_REQUIRED")
            self._save(side)
            return {"ok": True, "state": self.adapter.queue.get(task_id)["state"]}

    def report(self, task_id: str, token: str, summary: str):
        with self.lock:
            side = self._load()
            lease = side.get("leases", {}).get(task_id) or {}
            if lease.get("rejected"):
                self.adapter.ledger.append("TASK_BLOCKED", task_id, {"reason": "review_rejected"},
                                           actor="reviewer")
                return {"ok": False, "error": "review_rejected", "promoted": False}
            if lease.get("token") != token:
                return {"ok": False, "error": "lease_mismatch", "promoted": False}
            record = self.adapter.queue.get(task_id)
            if record["state"] != "RUNNING":
                return {"ok": False, "error": "not_running", "state": record["state"], "promoted": False}
            packet = {"summary": summary, "digest": artifact_digest({"summary": summary})}
            self.adapter.queue.transition(task_id, "COMPLETED", result_packet=packet)
            lease["promoted"] = True
            self._save(side)
            self.adapter.ledger.append("TASK_COMPLETED", task_id, {"digest": packet["digest"]},
                                       actor=lease.get("owner") or "worker")
            return {"ok": True, "promoted": True, "state": "COMPLETED", "digest": packet["digest"]}

    def reconcile(self):
        with self.lock:
            changed = self.reconcile_unlocked()
            return {"ok": True, "blocked": changed}

    def reconcile_unlocked(self):
        side = self._load()
        blocked = []
        now = time.time()
        for task_id, lease in list((side.get("leases") or {}).items()):
            if lease.get("promoted") or lease.get("rejected"):
                continue
            age = now - float(lease.get("beat") or 0)
            if age <= float(lease.get("lease_s") or 0):
                continue
            record = self.adapter.queue.get(task_id)
            if record["state"] == "RUNNING":
                self.adapter.queue.transition(task_id, "BLOCKED",
                                              dispatch_last_error="LEASE_EXPIRED")
                self.adapter.ledger.append("TASK_BLOCKED", task_id, {"reason": "LEASE_EXPIRED"},
                                           actor="reconcile")
                blocked.append(task_id)
        if blocked:
            self._save(side)
        return blocked

    def _load(self) -> dict:
        if not self.sidecar_path.exists():
            return {"idempotency": {}, "leases": {}}
        return json.loads(self.sidecar_path.read_text(encoding="utf-8"))

    def _save(self, side: dict) -> None:
        self.sidecar_path.write_text(json.dumps(side), encoding="utf-8")
