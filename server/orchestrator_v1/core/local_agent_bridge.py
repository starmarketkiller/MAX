"""Outbound-only Local Agent Bridge coordination for approved local tasks.

The backend never reaches into a workstation.  A separately authenticated
client polls this store, leases one Router-approved job, executes only the
bounded local handler, and returns a verifier receipt.  This module does not
route tasks and exposes no generic command or shell primitive.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _iso(now=None):
    return (now or datetime.now(timezone.utc)).isoformat()


class LocalAgentBridgeV1:
    CAPABILITY = "complex_code_change"
    READ_ONLY_CAPABILITY = "bounded_read_only_analysis"
    CAPABILITIES = {CAPABILITY, READ_ONLY_CAPABILITY}
    ACTION_CAPABILITIES = {
        "conversational_programming": CAPABILITY,
        "repo_inspection_v1": READ_ONLY_CAPABILITY,
    }
    MAX_ATTEMPTS = 2  # initial execution plus one bounded retry

    # LOCAL_BRIDGE_REWORK_REDISPATCH_FIX_V1: the complete set of values ever
    # assigned to a job's "status" in this module is QUEUED (dispatch(), and
    # report_failure()'s retry reset), LEASED (claim()), FAILED (claim()'s own
    # lost-task-record cleanup and report_failure()'s exhausted-attempts
    # terminal state) and COMPLETED (submit_result()) - audited by grepping
    # every `job["status"] = ...` / `job.update({"status": ...})` site below.
    # "EXPIRED" is accepted as a synonym for "not active" (kept for forward
    # compatibility with a future lease-sweep) but nothing assigns it today.
    #
    # Only QUEUED/LEASED mean "this job is still pending or being worked on
    # right now" - dispatch()'s idempotency guard must short-circuit on those
    # ONLY. Treating COMPLETED as "not FAILED/EXPIRED, so still active" (the
    # pre-fix guard) silently blocked every legitimate rework re-dispatch of
    # an already-completed task_id: the Dynamic Specialist Review hands the
    # SAME task_id back to QUEUED after a human reject + reviewer rework, and
    # dispatch() must be able to queue a fresh job for it.
    # TC-05: FINALIZING = the bridge has ACCEPTED a result intent for the current pickup and the effect is being applied (fencing). A job in commit is
    # "being worked on right now": it must not be re-dispatched, swept back to QUEUED, revoked, failed, renewed or resumed underneath the effect.
    ACTIVE_JOB_STATES = {"QUEUED", "LEASED", "FINALIZING"}
    APPLIED_TASK_STATES = frozenset({"COMPLETED", "WAITING_APPROVAL"})   # where accept_local_bridge_result() leaves the task when the effect was applied

    def __init__(self, orchestrator, *, state_path, secret="", heartbeat_ttl=45,
                 lease_seconds=300, max_requests_per_minute=60, clock=time.time, admission=None, admit=None,
                 require_authenticated_identity=False):
        self.orchestrator = orchestrator
        self.queue = orchestrator.queue
        self.admit = admit        # TC-02: callable(task_id) -> bool; None = no perimeter (explicit operator rollback)
        # TC-04: True = a job is handed out ONLY when the bridge identity was authenticated by protocol-v2 admission (per-agent keys). With the legacy
        # shared secret the bridge_id is a declared label, so this fails closed instead of pretending it is an identity.
        self.require_authenticated_identity = bool(require_authenticated_identity)
        self.ledger = orchestrator.ledger
        self.state_path = Path(state_path)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.secret = secret
        # Optional strict protocol-v2 admission (jarvis_v1.bridge_admission.GuardedAdmission). When set it is the ONLY way in:
        # the shared-secret path is never consulted (no downgrade). None = legacy behaviour, unchanged.
        self.admission = admission
        self.heartbeat_ttl = max(10, int(heartbeat_ttl))
        self.lease_seconds = max(30, int(lease_seconds))
        self.max_requests_per_minute = max(5, int(max_requests_per_minute))
        self.clock = clock
        self._lock = threading.RLock()
        self._nonces = {}
        self._requests = {}
        if not self.state_path.exists():
            self._save({"schema_version": 1, "bridges": {}, "jobs": {}})

    @property
    def configured(self):
        return self.admission is not None or len(self.secret) >= 32

    def job_status(self, task_id):
        """Read-only: this task's bridge job status, or None if it has no
        job. SAFE_ORPHANED_TASK_RESUME_V1 uses this to refuse resuming a task
        whose bridge job is still genuinely active (ACTIVE_JOB_STATES) -
        without exposing the private _load()/_save() write API."""
        with self._lock:
            data = self._load()
        job = data["jobs"].get(task_id)
        return job["status"] if job else None

    def _load(self):
        with self.state_path.open(encoding="utf-8") as handle:
            return json.load(handle)

    @contextmanager
    def _txn(self):
        """TC-04: ONE critical section across threads AND processes for every read-modify-write of the state file (the RLock alone only serialised
        threads: two server processes could hand the same job out twice)."""
        from orchestrator_v1.core.identity_lock import IdentityLock
        with self._lock, IdentityLock(self.state_path.with_suffix(self.state_path.suffix + ".lock"), timeout=10, label="local-bridge-state"):
            yield

    def _save(self, data):
        temporary = self.state_path.with_suffix(self.state_path.suffix + ".tmp")
        temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, self.state_path)

    def verify_request(self, *, bridge_id, method, path, timestamp, nonce, body, signature):
        """Verify HMAC, freshness, replay and a conservative per-bridge rate limit."""
        if not self.configured:
            raise PermissionError("bridge authentication is not configured")
        try:
            numeric_timestamp = int(timestamp)
        except (TypeError, ValueError):
            raise PermissionError("invalid bridge timestamp")
        now = int(self.clock())
        if abs(now - numeric_timestamp) > 60:
            raise PermissionError("stale bridge request")
        if not bridge_id or not nonce or not signature:
            raise PermissionError("incomplete bridge authentication")
        with self._lock:
            self._nonces = {key: value for key, value in self._nonces.items()
                            if now - value <= 120}
            nonce_key = f"{bridge_id}:{nonce}"
            if nonce_key in self._nonces:
                raise PermissionError("replayed bridge request")
            window = [value for value in self._requests.get(bridge_id, []) if now - value < 60]
            if len(window) >= self.max_requests_per_minute:
                raise RuntimeError("bridge rate limit exceeded")
            if self.admission is not None:
                self.admission(bridge_id=bridge_id, method=str(method).upper(), path=path, timestamp=numeric_timestamp,
                               nonce=nonce, body=body, signature=signature)          # PermissionError on any failure
                window.append(now)
                self._requests[bridge_id] = window
                return
            body_hash = hashlib.sha256(body).hexdigest()
            canonical = "\n".join([method.upper(), path, str(timestamp), nonce, body_hash])
            expected = hmac.new(self.secret.encode(), canonical.encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(expected, signature):
                raise PermissionError("invalid bridge signature")
            self._nonces[nonce_key] = now
            window.append(now)
            self._requests[bridge_id] = window

    def heartbeat(self, bridge_id, capabilities, status="ONLINE"):
        allowed = sorted(set(capabilities or []) & self.CAPABILITIES)
        with self._txn():
            data = self._load()
            data["bridges"][bridge_id] = {
                "bridge_id": bridge_id, "status": status if status in ("ONLINE", "DEGRADED") else "DEGRADED",
                "capabilities": allowed, "last_heartbeat": _iso(), "last_heartbeat_epoch": self.clock(),
            }
            self._save(data)
        self.ledger.append("TOOL_USED", None,
                           {"tool": "local_agent_bridge_heartbeat", "bridge_id": bridge_id, "status": status,
                            "capabilities": allowed}, actor="local_agent_bridge_v1")
        return self.status(bridge_id)

    def status(self, bridge_id=None):
        with self._lock:
            data = self._load()
        items = []
        now = self.clock()
        for item in data["bridges"].values():
            current = dict(item)
            age = max(0, now - float(current.get("last_heartbeat_epoch") or 0))
            current["heartbeat_age_seconds"] = round(age, 1)
            if age > self.heartbeat_ttl:
                current["status"] = "OFFLINE"
            items.append(current)
        if bridge_id:
            return next((item for item in items if item["bridge_id"] == bridge_id),
                        {"bridge_id": bridge_id, "status": "OFFLINE", "capabilities": []})
        return {"configured": self.configured, "count": len(items), "items": items}

    def _eligible_bridge_exists(self, capability=None):
        capability = capability or self.CAPABILITY
        return any(item["status"] in ("ONLINE", "DEGRADED") and
                   capability in item["capabilities"]
                   for item in self.status()["items"])

    def can_execute(self, task_record):
        """Read-only capability probe used by recovery; routing remains in Core."""
        capability = self.ACTION_CAPABILITIES.get(task_record.get("action"))
        return bool(self.configured and capability and self._eligible_bridge_exists(capability))

    def dispatch(self, task_record, decision, handler):
        """Queue an already-routed local job; return False when no bridge can execute it."""
        capability = self.ACTION_CAPABILITIES.get(task_record.get("action"))
        if not capability or not self.configured or not self._eligible_bridge_exists(capability):
            return False
        prompt = handler.build_prompt(task_record)
        client_record = {key: task_record.get(key) for key in
                         ("task_id", "manifest", "action", "action_params")}
        with self._txn():
            data = self._load()
            existing = data["jobs"].get(task_record["task_id"])
            if existing and existing["status"] in self.ACTIVE_JOB_STATES:
                return True
            data["jobs"][task_record["task_id"]] = {
                "job_id": f"lab_{uuid.uuid4().hex[:16]}", "task_id": task_record["task_id"],
                "status": "QUEUED", "capability": capability,
                "executor": decision.executor, "model": decision.agent["model_or_runtime"].split(" ")[0],
                "prompt": prompt, "task_record": client_record, "attempts": 0,
                "lease": None, "created_at": _iso(), "updated_at": _iso(),
                "result_id": None, "result_digest": None,
            }
            self._save(data)
        self.queue.transition(task_record["task_id"], "WAITING_PROVIDER",
                              local_bridge={"status": "QUEUED", "capability": capability})
        self.ledger.append("TASK_QUEUED", task_record["task_id"],
                           {"queue": "local_agent_bridge_v1", "capability": capability,
                            "executor": decision.executor},
                           actor="local_agent_bridge_v1")
        return True

    def claim(self, bridge_id, capabilities):
        offered = set(capabilities or []) & self.CAPABILITIES
        if not offered:
            return None
        if self.status(bridge_id)["status"] == "OFFLINE":
            return None
        if self.require_authenticated_identity and self.admission is None:
            return None                              # TC-04: no authenticated identity available -> nothing is handed out (fail closed)
        with self._txn():
            data = self._load()
            now = datetime.now(timezone.utc)
            for job in sorted(data["jobs"].values(), key=lambda item: item["created_at"]):
                if job["status"] == "LEASED" and job.get("lease"):
                    if datetime.fromisoformat(job["lease"]["expires_at"]) <= now:
                        job["status"], job["lease"] = "QUEUED", None
                if job["status"] != "QUEUED" or job["attempts"] >= self.MAX_ATTEMPTS:
                    continue
                try:
                    task = self.queue.get(job["task_id"])
                except KeyError:
                    job["status"] = "FAILED"
                    continue
                if task["state"] != "WAITING_PROVIDER" or job["capability"] not in offered:
                    continue
                if not self._admitted(job["task_id"]):      # TC-02: STOP / owner scope withdrawn while the job waited: not handed out, attempt untouched
                    continue
                token = secrets.token_urlsafe(32)
                job["status"] = "LEASED"
                job["attempts"] += 1
                job["lease"] = {"bridge_id": bridge_id, "token": token,
                                "expires_at": _iso(now + timedelta(seconds=self.lease_seconds)),
                                # TC-04: the pickup claim: unique id (never the token), attempt, the identity it was taken under, the task it covers
                                "claim_id": hashlib.sha256(token.encode()).hexdigest()[:16], "attempt": job["attempts"],
                                "identity": self._identity(bridge_id), "task_digest": self._task_digest(job)}
                job["updated_at"] = _iso(now)
                self._save(data)
                self._claim_events(job["task_id"], job["lease"], bridge_id)
                return {key: job[key] for key in ("job_id", "task_id", "capability", "executor",
                                                   "model", "prompt", "task_record", "lease")}
            self._save(data)
        return None

    def _admitted(self, task_id):
        if self.admit is None:
            return True
        try:
            return self.admit(task_id) is True
        except Exception:  # noqa: BLE001 - fail closed
            return False

    def _identity(self, bridge_id):
        authenticated = self.admission is not None
        return {"bridge_id": bridge_id, "authenticated": authenticated,
                "scheme": "NEXUS-BRIDGE-2" if authenticated else "SHARED_SECRET_DECLARED_ID"}

    @staticmethod
    def _task_digest(job):
        return hashlib.sha256(json.dumps(job.get("task_record"), sort_keys=True, default=str).encode()).hexdigest()[:32]

    def _claim_events(self, task_id, lease, bridge_id):
        """TC-04: the claim events are idempotent per claim_id: a crash between the state write and the ledger, or a reconciler in another
        process, can never leave a claim with zero or two events."""
        # TC-06: the PICKUP is only a claim. TASK_EXECUTION_STARTED is written by report_start(), i.e. only when the authenticated worker says it began.
        self.ledger.append_once("TASK_CLAIMED", task_id,
                                {"transport": "local_agent_bridge_v1", "bridge_id": bridge_id, "attempt": lease["attempt"],
                                 "claim_id": lease["claim_id"], "authenticated": lease["identity"]["authenticated"]},
                                actor="local_agent_bridge_v1", dedupe_key=f"TASK_CLAIMED:{lease['claim_id']}")

    def report_start(self, task_id, bridge_id, lease_token):
        """TC-06: the worker reports that it actually began. Idempotent per claim; needs the live lease and the authority. A pickup is not a start."""
        with self._txn():
            data = self._load()
            job = self._leased_job(data, task_id, bridge_id, lease_token)
            if not self._admitted(task_id):
                raise PermissionError("bridge authority withdrawn")
            lease = dict(job["lease"])
            if not job.get("started"):
                job["started"] = {"claim_id": lease["claim_id"], "attempt": lease["attempt"], "at": _iso()}
                self._save(data)
        _, made = self.ledger.append_once(
            "TASK_EXECUTION_STARTED", task_id,
            {"transport": "local_agent_bridge_v1", "bridge_id": bridge_id, "attempt": lease["attempt"], "claim_id": lease["claim_id"],
             "authenticated": lease["identity"]["authenticated"], "reported_by": "worker"},
            actor="local_agent_bridge_v1", dedupe_key=f"TASK_EXECUTION_STARTED:{lease['claim_id']}")
        return {"task_id": task_id, "claim_id": lease["claim_id"], "attempt": lease["attempt"], "started": True, "first": bool(made)}

    def report_observed(self, task_id, bridge_id, lease_token, evidence):
        """TC-08 M3: the worker reports that the model call RETURNED for this claim: model name, response size and response digest (never the content).
        Three distinct stages exist: PICKED_UP (TASK_CLAIMED), START_INTENT (report_start, before the call) and EXECUTION_OBSERVED (this, after it).
        It needs the live lease, the authority and a prior START_INTENT of the SAME claim; a second report must carry identical evidence. It is a
        worker-asserted observation over an authenticated channel, not an independent attestation of the model run."""
        if (not isinstance(evidence, dict) or set(evidence) != {"model", "response_sha256", "response_bytes"} or not isinstance(evidence["model"], str)
                or not 0 < len(evidence["model"]) <= 200 or not isinstance(evidence["response_sha256"], str)
                or len(evidence["response_sha256"]) != 64 or any(c not in "0123456789abcdef" for c in evidence["response_sha256"])
                or isinstance(evidence["response_bytes"], bool) or not isinstance(evidence["response_bytes"], int) or evidence["response_bytes"] < 0):
            raise PermissionError("invalid execution evidence")
        with self._txn():
            data = self._load()
            job = self._leased_job(data, task_id, bridge_id, lease_token)
            if not self._admitted(task_id):
                raise PermissionError("bridge authority withdrawn")
            lease, started = dict(job["lease"]), job.get("started") or {}
            if started.get("claim_id") != lease["claim_id"]:
                raise PermissionError("no start was reported for this claim")           # an observation without an intent is refused
            if started.get("observed") and started["observed"].get("evidence") != evidence:
                raise PermissionError("a different observation was already recorded for this claim")
            first = not started.get("observed")
            if first:
                started["observed"] = {"at": _iso(), "evidence": dict(evidence)}
                job["started"] = started
                self._save(data)
        _, made = self.ledger.append_once(
            "TOOL_USED", task_id,
            {"tool": "local_agent_bridge_execution_observed", "bridge_id": bridge_id, "attempt": lease["attempt"], "claim_id": lease["claim_id"],
             "model": evidence["model"], "response_sha256": evidence["response_sha256"], "response_bytes": evidence["response_bytes"], "reported_by": "worker"},
            actor="local_agent_bridge_v1", dedupe_key=f"EXECUTION_OBSERVED:{lease['claim_id']}")
        return {"task_id": task_id, "claim_id": lease["claim_id"], "attempt": lease["attempt"], "observed": True, "first": bool(made)}

    def execution_stage(self, task_id):
        """Read-only: PICKED_UP / START_INTENT / EXECUTION_OBSERVED for the CURRENT claim of the job (None when there is no live pickup)."""
        with self._txn():
            job = self._load()["jobs"].get(task_id)
        lease = (job or {}).get("lease") or {}
        if not job or not lease.get("claim_id"):
            return None
        started = job.get("started") or {}
        if started.get("claim_id") != lease["claim_id"]:
            return "PICKED_UP"
        return "EXECUTION_OBSERVED" if started.get("observed") else "START_INTENT"

    def reconcile_claim_events(self):
        """Idempotent recovery after an interruption: every LEASED job gets its claim events exactly once. Returns the number created."""
        with self._txn():
            leased = [(task_id, dict(job["lease"])) for task_id, job in self._load()["jobs"].items()
                      if job["status"] == "LEASED" and (job.get("lease") or {}).get("claim_id")]
        created = 0
        for task_id, lease in leased:
            _, made = self.ledger.append_once("TASK_CLAIMED", task_id,
                                              {"transport": "local_agent_bridge_v1", "bridge_id": lease["bridge_id"], "attempt": lease["attempt"],
                                               "claim_id": lease["claim_id"], "authenticated": lease["identity"]["authenticated"]},
                                              actor="local_agent_bridge_v1", dedupe_key=f"TASK_CLAIMED:{lease['claim_id']}")
            created += int(made)
        return created

    def revoke_pickup(self, task_id, reason="OWNER_REVOKED"):
        """TC-04: withdraw a queued or handed-out job. Idempotent. The bridge's lease token stops working at once and the job is never handed out again
        (the task itself stays under the owner's control). Returns True only the first time."""
        with self._txn():
            data = self._load()
            job = data["jobs"].get(task_id)
            if not job or job["status"] in ("COMPLETED", "FAILED", "REVOKED", "FINALIZING"):
                return False                                  # TC-05: a pickup whose effect is in commit cannot be withdrawn (the caller is told)
            job.update({"status": "REVOKED", "lease": None, "revoked_reason": str(reason)[:120], "updated_at": _iso()})
            self._save(data)
        self.ledger.append_once("TASK_BLOCKED", task_id, {"transport": "local_agent_bridge_v1", "failure_class": "PICKUP_REVOKED",
                                                           "reason": str(reason)[:120]}, actor="local_agent_bridge_v1", dedupe_key=f"PICKUP_REVOKED:{task_id}")
        return True

    def _leased_job(self, data, task_id, bridge_id, lease_token):
        job = data["jobs"].get(task_id)
        if not job:
            raise KeyError("bridge job not found")
        lease = job.get("lease") or {}
        if job["status"] != "LEASED" or lease.get("bridge_id") != bridge_id or not hmac.compare_digest(
                str(lease.get("token") or ""), str(lease_token or "")):
            raise PermissionError("invalid bridge lease")
        if datetime.fromisoformat(lease["expires_at"]) <= datetime.now(timezone.utc):
            raise PermissionError("expired bridge lease")
        if lease.get("task_digest") is not None and lease["task_digest"] != self._task_digest(job):
            raise PermissionError("bridge claim no longer matches the task")      # TC-04: the task changed after the pickup
        if (lease.get("identity") or {}).get("bridge_id") not in (None, bridge_id):
            raise PermissionError("invalid bridge lease")
        return job

    def renew(self, task_id, bridge_id, lease_token):
        with self._txn():
            data = self._load()
            job = self._leased_job(data, task_id, bridge_id, lease_token)
            if not self._admitted(task_id):          # TC-04: renewing EXTENDS the authority window: it must still hold
                raise PermissionError("bridge authority withdrawn")
            job["lease"]["expires_at"] = _iso(datetime.now(timezone.utc) +
                                                 timedelta(seconds=self.lease_seconds))
            job["updated_at"] = _iso()
            self._save(data)
        self.ledger.append("TOOL_USED", task_id,
                           {"tool": "local_agent_bridge_lease_renew", "bridge_id": bridge_id},
                           actor="local_agent_bridge_v1")
        return {"task_id": task_id, "lease_expires_at": job["lease"]["expires_at"]}

    def submit_result(self, task_id, bridge_id, lease_token, result_id, response_text, verification):
        if not isinstance(result_id, str) or not result_id.strip():
            raise ValueError("result_id required")
        digest = hashlib.sha256(json.dumps({"response_text": response_text,
                                            "verification": verification}, sort_keys=True).encode()).hexdigest()
        self._deliver_pending(task_id)                       # TC-06: a call after an interruption first completes a delivery already owed
        with self._txn():
            data = self._load()
            job = data["jobs"].get(task_id)
            if job and job.get("result_id") == result_id:
                if job.get("result_digest") != digest:
                    raise PermissionError("result id replayed with different payload")
                return self.queue.get(task_id)
            if job and job["status"] == "FINALIZING":
                self._same_intent(job, bridge_id, lease_token, result_id, digest)      # TC-05: only the SAME accepted intent may resume
                replay = True
            else:
                job = self._leased_job(data, task_id, bridge_id, lease_token)
                if not self._admitted(task_id):             # TC-02: a result is an effect: the authority must still hold when it is accepted
                    raise PermissionError("bridge authority withdrawn")
                lease = job["lease"]                         # TC-05 fencing: the intent is recorded under the SAME lock that validated the pickup
                job["finalizing"] = {"claim_id": lease.get("claim_id"), "attempt": lease.get("attempt"), "bridge_id": bridge_id,
                                     "result_id": result_id, "digest": digest, "since": _iso()}
                job.update({"status": "FINALIZING", "updated_at": _iso()})
                self._save(data)
                replay = False
            executor = job["executor"]
            receipt = self._receipt_of(task_id, job)
        if replay and self._receipt_matches(task_id, receipt):
            record = self.queue.get(task_id)                 # TC-06: the queue carries THIS intent's exact receipt: the effect happened, never apply it twice
        else:
            if replay and not self._admitted(task_id):
                raise PermissionError("bridge authority withdrawn")
            try:
                record = self.orchestrator.accept_local_bridge_result(
                    task_id, executor=executor, response_text=response_text,
                    verification=verification, bridge_id=bridge_id, receipt=receipt)
            except BaseException as exc:
                state = self._queue_state(task_id)
                if state == "WAITING_PROVIDER":              # nothing was applied: hand the pickup back exactly as before the attempt
                    self._abort_finalizing(task_id, result_id, digest)
                    raise
                if isinstance(exc, AssertionError) and self._receipt_matches(task_id, receipt):
                    record = self.queue.get(task_id)         # a concurrent finaliser applied the SAME intent (same receipt): idempotent
                else:
                    raise                                   # effect state unknown: stay FINALIZING for reconcile_finalizing()
        with self._txn():
            data = self._load()
            job = data["jobs"][task_id]
            if job["status"] == "COMPLETED" and job.get("result_id") == result_id and job.get("result_digest") == digest:
                return record                                # another finaliser of the same intent got here first
            fin = job.get("finalizing") or {}
            if job["status"] != "FINALIZING" or fin.get("result_id") != result_id or fin.get("digest") != digest:
                raise PermissionError("finalization no longer owned")
            if not self._receipt_matches(task_id, receipt):     # TC-07: no completion without the receipt of THIS intent: stays FINALIZING (reconcile: unverified)
                raise PermissionError("no matching receipt: the result is not completed")
            job.update({"status": "COMPLETED", "lease": None, "finalizing": None, "delivery": "PENDING", "result_bridge": bridge_id,
                        "receipt": receipt, "result_id": result_id, "result_digest": digest, "updated_at": _iso()})
            self._save(data)
        self._deliver(task_id, bridge_id, result_id)
        return record

    # ---- TC-06: exact receipt and delivery outbox ----------------------------------------------------------------------------------------
    RECEIPT_KEYS = ("schema", "task_id", "claim_id", "attempt", "bridge_id", "identity", "task_digest", "result_id", "result_digest")

    def _receipt_of(self, task_id, job):
        """What the queue must carry for THIS intent: task, claim, attempt, bridge, the identity it was taken under (scheme and flag only: no secret),
        the task digest and the result id/digest. Built from the intent and the lease, both written under the validating lock."""
        fin, lease = job.get("finalizing") or {}, job.get("lease") or {}
        ident = lease.get("identity") or {}
        return {"schema": "bridge-receipt-v1", "task_id": task_id, "claim_id": fin.get("claim_id"), "attempt": fin.get("attempt"),
                "bridge_id": fin.get("bridge_id"), "identity": {"authenticated": bool(ident.get("authenticated")), "scheme": ident.get("scheme")},
                "task_digest": lease.get("task_digest"), "result_id": fin.get("result_id"), "result_digest": fin.get("digest")}

    def _receipt_matches(self, task_id, expected):
        """True only when the task record carries a receipt equal to `expected` on every key. A state of COMPLETED or WAITING_APPROVAL alone proves nothing."""
        try:
            stored = self.queue.get(task_id).get("bridge_receipt")
        except KeyError:
            return False
        if not isinstance(stored, dict) or not isinstance(expected, dict):
            return False
        return all(stored.get(key) == expected.get(key) and expected.get(key) is not None for key in self.RECEIPT_KEYS)

    # TC-08 M1: a TRANSIENT failure to write the task event (I/O, lock, ledger) is retried a bounded number of times, then parked as
    # TRANSIENT_EXHAUSTED; a receipt that can never be repaired (UNREPAIRABLE) or an identity that does not match is blocked at once and never retried.
    # The bound is a STRUCTURAL limit, not a calibrated operational threshold: it only has to be finite. The owner/VEGETA may change it.
    MAX_DELIVERY_REPAIR_ATTEMPTS = 3
    BLOCKED_STATES = ("BLOCKED_NO_RECEIPT", "BLOCKED_EVENT_REPAIR")

    def _identity_matches(self, job, task_id, bridge_id, result_id):
        """TC-08 M2: the bridge-store job, the receipt it stored and the arguments of THIS delivery must describe the same result and the same bridge."""
        stored = job.get("receipt") or {}
        return (stored.get("task_id") == task_id and stored.get("result_id") == result_id == job.get("result_id")
                and stored.get("result_digest") == job.get("result_digest") and stored.get("bridge_id") == bridge_id == job.get("result_bridge"))

    def _deliver(self, task_id, bridge_id, result_id):
        """Outbox: the job is COMPLETED with delivery PENDING (one bridge-store write); the task event is repaired from the receipt (idempotent),
        RESULT_DELIVERED is written once, then the job is marked DELIVERED. Any step can be replayed after a crash."""
        with self._txn():
            job = dict(self._load()["jobs"].get(task_id) or {})
        stored = job.get("receipt")
        if not self._receipt_matches(task_id, stored):          # TC-07: a delivery needs the receipt of the intent, task, attempt, identity and result
            self._set_delivery(task_id, result_id, "BLOCKED_NO_RECEIPT", reason="NO_MATCHING_RECEIPT")
            return False
        if not self._identity_matches(job, task_id, bridge_id, result_id):     # TC-08: never deliver a result under another result's or bridge's identity
            self._set_delivery(task_id, result_id, "BLOCKED_NO_RECEIPT", reason="IDENTITY_MISMATCH")
            return False
        repair = getattr(self.orchestrator, "repair_local_bridge_events", None)
        if callable(repair):
            try:
                repaired = repair(task_id)
            except Exception as exc:                            # transient: counted, retried a bounded number of times
                return self._note_repair_failure(task_id, result_id, type(exc).__name__)
            if repaired is not True:                            # definitive: the record can never yield the event
                self._set_delivery(task_id, result_id, "BLOCKED_EVENT_REPAIR", reason="UNREPAIRABLE")
                return False
        self._delivered(task_id, bridge_id, result_id)
        self._set_delivery(task_id, result_id, "DELIVERED")
        return True

    def _note_repair_failure(self, task_id, result_id, error_name):
        with self._txn():
            data = self._load()
            job = data["jobs"].get(task_id)
            if job and job["status"] == "COMPLETED" and job.get("result_id") == result_id and job.get("delivery") == "PENDING":
                job["delivery_attempts"] = int(job.get("delivery_attempts") or 0) + 1
                job["delivery_last_error"] = error_name                      # the exception CLASS only: no message, no payload
                if job["delivery_attempts"] >= self.MAX_DELIVERY_REPAIR_ATTEMPTS:
                    job["delivery"], job["delivery_blocked_reason"] = "BLOCKED_EVENT_REPAIR", "TRANSIENT_EXHAUSTED"
                job["updated_at"] = _iso()
                self._save(data)
        return False

    def retry_blocked_delivery(self, task_id, result_id):
        """TC-08 M1: EXPLICIT recovery of a delivery parked as TRANSIENT_EXHAUSTED. Only that case, only for the SAME result and attempt (the receipt stored
        in the job must still be the receipt the queue carries); UNREPAIRABLE or identity-mismatched deliveries are refused. It grants one fresh bounded
        budget; it never writes an event by itself and RESULT_DELIVERED stays idempotent."""
        with self._txn():
            data = self._load()
            job = data["jobs"].get(task_id)
            if not job or job["status"] != "COMPLETED" or job.get("result_id") != result_id or job.get("delivery") != "BLOCKED_EVENT_REPAIR":
                raise PermissionError("no blocked delivery for this result")
            if job.get("delivery_blocked_reason") != "TRANSIENT_EXHAUSTED":
                raise PermissionError("this delivery is blocked for a reason that a retry cannot change")
            if not self._receipt_matches(task_id, job.get("receipt")) or not self._identity_matches(job, task_id, job.get("result_bridge"), result_id):
                raise PermissionError("the stored receipt no longer matches the task record")
            job.update({"delivery": "PENDING", "delivery_attempts": 0, "delivery_blocked_reason": None,
                        "delivery_recoveries": int(job.get("delivery_recoveries") or 0) + 1, "updated_at": _iso()})
            self._save(data)
            bridge_id = job["result_bridge"]
        return self._deliver(task_id, bridge_id, result_id)

    def _set_delivery(self, task_id, result_id, value, reason=None):
        with self._txn():
            data = self._load()
            job = data["jobs"].get(task_id)
            if job and job["status"] == "COMPLETED" and job.get("result_id") == result_id and job.get("delivery") in ("PENDING",) + self.BLOCKED_STATES:
                job["delivery"] = value
                job["delivery_blocked_reason"] = reason if value in self.BLOCKED_STATES else None
                self._save(data)

    def _deliver_pending(self, task_id=None):
        with self._txn():
            owed = [(t, j.get("result_bridge"), j.get("result_id")) for t, j in self._load()["jobs"].items()
                    if (task_id is None or t == task_id) and j["status"] == "COMPLETED" and j.get("delivery") == "PENDING"]
        return sum(1 for t, bridge_id, result_id in owed if self._deliver(t, bridge_id, result_id))

    def reconcile_delivery(self):
        """Recovery of the delivery outbox: every COMPLETED job with delivery PENDING that carries its exact receipt gets its events exactly once.
        Returns the number SETTLED; blocked ones are counted by delivery_health()."""
        return self._deliver_pending(None)

    def delivery_health(self):
        """Counts for the boot witness: owed (PENDING), blocked (no receipt / event not repairable). Read-only."""
        with self._txn():
            jobs = list(self._load()["jobs"].values())
        done = [j for j in jobs if j["status"] == "COMPLETED"]
        states = [j.get("delivery") for j in done]
        return {"pending": states.count("PENDING"), "blocked": sum(1 for s in states if str(s).startswith("BLOCKED")), "delivered": states.count("DELIVERED"),
                "blocked_retryable": sum(1 for j in done if j.get("delivery") == "BLOCKED_EVENT_REPAIR" and j.get("delivery_blocked_reason") == "TRANSIENT_EXHAUSTED"),
                "finalizing_open": sum(1 for j in jobs if j["status"] == "FINALIZING")}      # an intent no receipt could prove: at boot nothing is live, so it is a finding

    # ---- TC-05: finalisation fencing helpers --------------------------------------------------------------------------------------------------
    def _queue_state(self, task_id):
        try:
            return self.queue.get(task_id)["state"]
        except KeyError:
            return None

    def _same_intent(self, job, bridge_id, lease_token, result_id, digest):
        fin, lease = job.get("finalizing") or {}, job.get("lease") or {}
        if (fin.get("bridge_id") != bridge_id or fin.get("result_id") != result_id or fin.get("digest") != digest
                or not hmac.compare_digest(str(lease.get("token") or ""), str(lease_token or ""))):
            raise PermissionError("finalization in progress for another result")

    def _abort_finalizing(self, task_id, result_id, digest):
        with self._txn():
            data = self._load()
            job = data["jobs"].get(task_id)
            fin = (job or {}).get("finalizing") or {}
            if job and job["status"] == "FINALIZING" and fin.get("result_id") == result_id and fin.get("digest") == digest:
                job.update({"status": "LEASED", "finalizing": None, "updated_at": _iso()})
                self._save(data)

    def _delivered(self, task_id, bridge_id, result_id):
        with self._txn():
            receipt = (self._load()["jobs"].get(task_id) or {}).get("receipt") or {}
        self.ledger.append_once("RESULT_DELIVERED", task_id,
                                {"transport": "local_agent_bridge_v1", "bridge_id": bridge_id, "result_id": result_id,
                                 "claim_id": receipt.get("claim_id"), "attempt": receipt.get("attempt"), "result_digest": receipt.get("result_digest")},
                                actor="local_agent_bridge_v1", dedupe_key=f"RESULT_DELIVERED:{task_id}:{result_id}")

    def reconcile_finalizing(self):
        """TC-05: recovery after an interruption between 'intent accepted' and 'bookkeeping written'. The TASK QUEUE is the source of truth for whether
        the effect happened: applied -> the job becomes COMPLETED (reconciled, one RESULT_DELIVERED); still WAITING_PROVIDER -> nothing was applied, the
        pickup goes back to LEASED; another task state -> the job is REVOKED (never reported as delivered); task unknown -> left FINALIZING (undecidable).
        Idempotent. Returns the counts."""
        counts = {"completed": 0, "reverted": 0, "revoked": 0, "undecided": 0, "unverified": 0}
        delivered = []
        with self._txn():
            data = self._load()
            for task_id, job in data["jobs"].items():
                if job["status"] != "FINALIZING":
                    continue
                state, fin = self._queue_state(task_id), job.get("finalizing") or {}
                proved = self._receipt_of(task_id, job)
                if self._receipt_matches(task_id, proved):
                    job.update({"status": "COMPLETED", "lease": None, "finalizing": None, "receipt": proved, "result_id": fin.get("result_id"),
                                "result_digest": fin.get("digest"), "reconciled": True, "delivery": "PENDING",
                                "result_bridge": fin.get("bridge_id"), "updated_at": _iso()})
                    delivered.append((task_id, fin.get("bridge_id"), fin.get("result_id")))
                    counts["completed"] += 1
                elif state in self.APPLIED_TASK_STATES:
                    counts["unverified"] += 1       # TC-06: applied state WITHOUT this intent's exact receipt: not proof, left FINALIZING, never delivered
                elif state == "WAITING_PROVIDER":
                    job.update({"status": "LEASED", "finalizing": None, "updated_at": _iso()})
                    counts["reverted"] += 1
                elif state is not None:
                    job.update({"status": "REVOKED", "lease": None, "finalizing": None, "revoked_reason": "TASK_STATE_CHANGED", "updated_at": _iso()})
                    counts["revoked"] += 1
                else:
                    counts["undecided"] += 1
            if counts["completed"] or counts["reverted"] or counts["revoked"]:
                self._save(data)
        for task_id, bridge_id, result_id in delivered:
            self._deliver(task_id, bridge_id, result_id)
        return counts

    def report_failure(self, task_id, bridge_id, lease_token, failure_class):
        safe_failure = str(failure_class or "LOCAL_BRIDGE_FAILURE")[:120]
        from core.ollama_worker import is_admission_denial
        waiting = is_admission_denial(safe_failure)
        with self._txn():
            data = self._load()
            job = self._leased_job(data, task_id, bridge_id, lease_token)
            retry = True if waiting else job["attempts"] < self.MAX_ATTEMPTS
            if waiting:                                     # TC-02: a WAIT is not an attempt (claim() counted it): give it back, keep a visible count
                job["attempts"] = max(0, job["attempts"] - 1)
                job["waits"] = int(job.get("waits") or 0) + 1
            job.update({"status": "QUEUED" if retry else "FAILED", "lease": None,
                        "last_error": safe_failure, "updated_at": _iso()})
            self._save(data)
        if waiting:
            self.ledger.append("TASK_BLOCKED", task_id,
                               {"transport": "local_agent_bridge_v1", "bridge_id": bridge_id,
                                "failure_class": safe_failure, "admission": "WAIT",
                                "retry_scheduled": True, "attempt": job["attempts"]},
                               actor="local_agent_bridge_v1")
            return {"task_id": task_id, "retry_scheduled": True, "attempt": job["attempts"],
                    "admission": "WAIT"}
        self.ledger.append("TASK_FAILED", task_id,
                           {"transport": "local_agent_bridge_v1", "bridge_id": bridge_id,
                            "failure_class": safe_failure,
                            "retry_scheduled": retry, "attempt": job["attempts"]},
                           actor="local_agent_bridge_v1")
        if not retry:
            self.orchestrator.fail_local_bridge_task(task_id, safe_failure)
        return {"task_id": task_id, "retry_scheduled": retry, "attempt": job["attempts"]}
