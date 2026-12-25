"""Admission gate, claim fencing and integration lock (MINIMUM-AUTONOMY-02).

Reuses TaskQueue claims (claim_next / assert_claim / transition(_claim_token=...)) as fencing tokens and IdentityLock
for the repository-wide integration critical section. Behaviour follows the LDC Admission prototype as described in the
register (identifier format, non-empty matching token, premium guard, approved digest); the prototype archive itself was
not available on this PC (MA2-F02), so this is a re-implementation, not the archived code."""
import uuid
import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone

from orchestrator_v1.core.identity_lock import IdentityLock, process_state, DEAD

from . import common

TASK_RE = re.compile(r"^TASK_(MA|LDC|GOAL|TR|DT|OAC)_[0-9A-Za-z_]{1,40}$")
ALLOWED_ACTIONS = {"minimum_loop", "goal_intake", "minimum_readonly_oac011"}
LEASE_S = 900


class AdmissionRefused(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def owner_id():
    return "minimum-loop:%d" % os.getpid()


def canonical_sha(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def approval_digest(manifest, mission):
    """What the approver approved: the manifest intent and, for catalog missions, the exact mission spec + tests."""
    return canonical_sha({"manifest": {k: v for k, v in manifest.items() if k != "created_at"}, "mission": mission})


def admit(record, *, token, mission, stop_requested):
    """Fail-closed admission before any execution step. Raises AdmissionRefused(reason)."""
    tid = record.get("task_id")
    if not isinstance(tid, str) or not TASK_RE.fullmatch(tid):
        raise AdmissionRefused("TASK_ID_FORMAT")
    if record.get("action") not in ALLOWED_ACTIONS:
        raise AdmissionRefused("ACTION_NOT_ALLOWED")
    if not isinstance(token, str) or not token:
        raise AdmissionRefused("CLAIM_TOKEN_EMPTY")
    claim = record.get("dispatch_claim") or {}
    fence = claim.get("executor_fence") or claim.get("token")
    if token != fence:
        raise AdmissionRefused("CLAIM_TOKEN_MISMATCH")
    try:
        if datetime.fromisoformat(claim["lease_expires_at"]) <= datetime.now(timezone.utc):
            raise AdmissionRefused("CLAIM_EXPIRED")
    except (KeyError, TypeError, ValueError):
        raise AdmissionRefused("CLAIM_EXPIRY_UNREADABLE")
    man = record.get("manifest") or {}
    if man.get("premium_allowed") is not False:
        raise AdmissionRefused("PREMIUM_NOT_FALSE")
    params = record.get("action_params") or {}
    if not params.get("approved_by") and record.get("proposal_state") != "APPROVED":
        raise AdmissionRefused("NOT_APPROVED")
    if record.get("action") == "minimum_readonly_oac011":
        if tid != "TASK_OAC_011" or params.get("mission_id") != "OAC-011" or params.get("read_only") is not True:
            raise AdmissionRefused("READONLY_SCOPE_INVALID")
        from . import review_bridge
        prepared = review_bridge.prepared_oac011()
        if prepared.get("admission_status") != "PREPARED_NOT_ADMITTED" or prepared.get("execution_authorized"):
            raise AdmissionRefused("OAC011_ADMISSION_STATE_INVALID")
        try:
            admission = review_bridge.require_owner_admission()
        except review_bridge.ReviewRefused as e:
            raise AdmissionRefused(e.reason)
        if params.get("admission_grant_id") != admission.get("grant_id"):
            raise AdmissionRefused("OWNER_ADMISSION_REQUIRED")
        if params.get("admission_mac") != admission.get("grant_mac"):
            raise AdmissionRefused("OWNER_ADMISSION_REQUIRED")
        if stop_requested:
            raise AdmissionRefused("STOP_PRESENT")
        return True
    if record.get("action") == "minimum_loop":
        if mission is None:
            raise AdmissionRefused("MISSION_UNKNOWN")
        expected = params.get("approved_digest")
        if not isinstance(expected, str) or len(expected) != 64:
            raise AdmissionRefused("APPROVED_DIGEST_MISSING")
        if approval_digest(man, mission) != expected:
            raise AdmissionRefused("APPROVED_DIGEST_MISMATCH")
        if str(mission.get("mission_id", "")).startswith("TR-"):      # MA3-F18: only TR missions; LDC training keeps its own path
            trading_admission(mission)
        try:
            from .mission_factory import validate_dag
            from . import oracle as _oracle
            kids = mission.get("microtasks") or []
            if kids:
                validate_dag([{"microtask_id": mt.get("microtask_id"), "depends_on": mt.get("depends_on") or []} for mt in kids])
                for mt in kids:
                    if not mt.get("microtask_id") or not mt.get("files_allowed") or not mt.get("acceptance_tests"):
                        raise AdmissionRefused("CHILD_INCOMPLETE")
                    for path in mt.get("files_allowed") or []:
                        norm = str(path).replace("\\", "/")
                        if ".." in norm or norm.startswith("MQL5/") or norm.endswith(".env"):
                            raise AdmissionRefused("FILE_NOT_ALLOWED")
                    if _oracle.load(mt.get("oracle_id") or mission.get("mission_id")) is None:
                        raise AdmissionRefused("ORACLE_MISSING")
        except Exception as e:  # noqa: BLE001 - invalid DAG is refused before any effect
            raise AdmissionRefused("DAG_" + str(e)[:80])
    if stop_requested:
        raise AdmissionRefused("STOP_PRESENT")
    return True


SEALED = (("2024-08-04", "2025-05-03"), ("2025-05-04", "2026-02-03"), ("2026-02-04", "2026-09-16"))
TR_SAFE_IMPORTS = {"bisect", "datetime", "json", "math", "re", "collections", "itertools", "functools"}


def trading_admission(mission):
    """MA03 §6-7: progressive admission of Trading missions (training only, never integrated into Trading).
    Fail-closed: an explicit owner-directive admission for THIS mission and spec digest, the essential controls qualified
    (evidence file present with the recorded digest), no integration, no unsafe import, no date inside a sealed window."""
    import hashlib as _h
    import json as _j
    rec = common.read_json(common.state_dir() / "tr_admission.json", {})
    entry = (rec.get("admitted") or {}).get(mission.get("mission_id"))
    if not entry or not str(entry.get("approved_by", "")).startswith("owner-directive:"):
        raise AdmissionRefused("TR_NOT_ADMITTED")
    q = rec.get("controls_qualification") or {}
    qp = common.state_dir() / "tr_controls_qualification.json"
    if not qp.exists() or _h.sha256(qp.read_bytes()).hexdigest() != q.get("sha256") or not common.read_json(qp, {}).get("all_passed"):
        raise AdmissionRefused("TR_CONTROLS_NOT_QUALIFIED")
    if mission.get("integration_authorized") is not False:
        raise AdmissionRefused("TR_INTEGRATION_NOT_ALLOWED")
    mt = (mission.get("microtasks") or [{}])[0]
    spec_digest = _h.sha256(_j.dumps(mt, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if entry.get("spec_sha256") != spec_digest:
        raise AdmissionRefused("TR_SPEC_CHANGED")
    if not set(mt.get("allowed_imports") or []) <= TR_SAFE_IMPORTS:
        raise AdmissionRefused("TR_UNSAFE_IMPORT")
    if mission.get("requires_independent_qualification"):
        independent_qualification_ok()
    text = _j.dumps(mt, ensure_ascii=False)
    for d in re.findall(r"\b(\d{4}-\d{2}-\d{2})\b", text):
        if any(a <= d <= b for a, b in SEALED):
            raise AdmissionRefused("TR_SEALED_DATE")
    return True


ESSENTIAL_CONTROL_FILES = ("integrity.py", "receipts.py", "loop.py", "confine.py", "candidates.py", "oracle.py", "agents.py", "policy.py")
PRODUCERS = ("claude", "producer", "jarvis", "agent-a", "agent-b", "agent-c")


def essential_controls_digest():
    """Digest of the essential control code, so an independent qualification is bound to exactly what it qualified."""
    import hashlib as _h
    from pathlib import Path as _P
    base = _P(__file__).resolve().parent
    h = _h.sha256()
    for f in ESSENTIAL_CONTROL_FILES:
        h.update(f.encode() + b"\0" + (base / f).read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def independent_qualification_ok():
    """ATC01 §7: a textual qualifier/verdict is not authority. The record must be MAC-bound to OID, artifact,
    contract, attempt, claim and report digest, and independently readable. Native VEGETA transport is absent,
    so this gate stays closed."""
    rec = common.read_json(common.state_dir() / "independent_controls_qualification.json", {}) or {}
    who = str(rec.get("qualifier", "")).strip().lower()
    if not who or any(who.startswith(x) for x in PRODUCERS):
        raise AdmissionRefused("TR_INDEPENDENT_QUALIFICATION_MISSING")
    required = ("oid", "artifact_sha256", "contract_sha256", "attempt", "claim_token_sha256", "report_sha256", "mac")
    if any(not rec.get(k) for k in required):
        raise AdmissionRefused("TR_INDEPENDENT_QUALIFICATION_NOT_AUTHENTICATED")
    # A local MAC or a documentary ACCEPT is not an authenticated independent transport.
    raise AdmissionRefused("TR_INDEPENDENT_QUALIFICATION_NOT_AUTHENTICATED")


def acquire(q, actions=ALLOWED_ACTIONS):
    """Next work item with a fencing token. First an interrupted RUNNING item whose holder is provably dead or whose lease
    expired (takeover); otherwise TaskQueue.claim_next (existing atomic priority/dependency selection, unchanged).
    Returns (record, token) or (None, reason)."""
    now = datetime.now(timezone.utc)
    reason = "NOTHING_ELIGIBLE"
    for rec in sorted(q.list_by_state("RUNNING"), key=lambda r: r.get("created_at", "")):
        if rec.get("action") not in actions:
            continue
        claim = rec.get("dispatch_claim") or {}
        holder_pid = None
        try:
            holder_pid = int(str(claim.get("owner_id", "")).rsplit(":", 1)[1])
        except (IndexError, ValueError):
            pass
        expired = True
        try:
            expired = datetime.fromisoformat(claim["lease_expires_at"]) <= now
        except (KeyError, TypeError, ValueError):
            pass
        if claim and not expired and not (holder_pid and process_state(holder_pid) == DEAD):
            reason = "CLAIM_HELD_BY_LIVE_OWNER"
            continue
        if (rec.get("action") == "minimum_readonly_oac011" and claim.get("token") and not expired
                and holder_pid and process_state(holder_pid) == DEAD):
            logical = claim["token"]
            previous_owner = claim.get("owner_id")
            try:
                previous_generation = int(claim.get("generation") or 0)
            except (TypeError, ValueError):
                reason = "CLAIM_TAKEOVER_LOST"
                continue
            fence = uuid.uuid4().hex
            resumed = dict(claim)
            resumed["owner_id"] = owner_id()
            resumed["executor_fence"] = fence
            resumed["generation"] = previous_generation + 1
            resumed["previous_owner_id"] = previous_owner
            resumed["resumed_at"] = now.isoformat()
            try:
                taken = q.transition(
                    rec["task_id"], "RUNNING", _expected_claim_token=logical, _expected_owner_id=previous_owner,
                    _expected_generation=previous_generation, _expected_state="RUNNING",
                    _require_takeover_eligible=True, dispatch_claim=resumed)
            except AssertionError:
                reason = "CLAIM_TAKEOVER_LOST"
                continue
            held = taken.get("dispatch_claim") or {}
            if held.get("executor_fence") != fence or held.get("owner_id") != owner_id() or held.get("token") != logical:
                reason = "CLAIM_TAKEOVER_LOST"
                continue
            common.append_jsonl(common.state_dir() / "recovery_lineage.jsonl", {
                "event": "READONLY_CLAIM_RESUME", "task_id": rec["task_id"],
                "mission_id": "OAC-011", "claim_sha256": hashlib.sha256(logical.encode()).hexdigest(),
                "previous_fence_sha256": hashlib.sha256(str(claim.get("executor_fence") or logical).encode()).hexdigest(),
                "current_fence_sha256": hashlib.sha256(fence.encode()).hexdigest(),
                "previous_owner_id": previous_owner, "generation": previous_generation + 1,
                "holder_dead": True, "same_logical_claim": True, "at": now.isoformat()})
            return taken, fence
        token = uuid.uuid4().hex
        try:
            previous_generation = int(claim.get("generation") or 0)
        except (TypeError, ValueError):
            previous_generation = 0
        new_claim = {"owner_id": owner_id(), "token": token, "executor_fence": token,
                     "generation": previous_generation + 1, "claimed_at": now.isoformat(),
                     "lease_expires_at": (now + timedelta(seconds=LEASE_S)).isoformat(), "takeover_of": claim.get("token")}
        try:
            taken = q.transition(rec["task_id"], "RUNNING", _expected_claim_token=claim.get("token"),
                                 _expected_owner_id=claim.get("owner_id"), _expected_generation=previous_generation,
                                 _expected_state="RUNNING", _require_takeover_eligible=True, dispatch_claim=new_claim)
        except AssertionError:
            reason = "CLAIM_TAKEOVER_LOST"
            continue
        if (taken.get("dispatch_claim") or {}).get("token") != token:
            reason = "CLAIM_TAKEOVER_LOST"
            continue
        common.append_jsonl(common.state_dir() / "recovery_lineage.jsonl", {
            "event": "CLAIM_TAKEOVER", "task_id": rec["task_id"],
            "mission_id": ((rec.get("action_params") or {}).get("mission_id")),
            "previous_claim_sha256": hashlib.sha256(str(claim.get("token") or "").encode()).hexdigest(),
            "current_claim_sha256": hashlib.sha256(token.encode()).hexdigest(),
            "at": now.isoformat()})
        return taken, token
    got = q.claim_next(owner_id(), lease_seconds=LEASE_S)
    if not got:
        return None, reason
    if got.get("action") not in actions:
        q.release_claim(got["task_id"], got["dispatch_claim"]["token"], error="ACTION_NOT_ALLOWED")
        return None, "ACTION_NOT_ALLOWED"
    token = got["dispatch_claim"]["token"]
    return q.transition(got["task_id"], "RUNNING", _claim_token=token, executor=owner_id()), token


def renew(q, task_id, token):
    now = datetime.now(timezone.utc)
    rec = q.assert_claim(task_id, token)
    claim = dict(rec["dispatch_claim"], lease_expires_at=(now + timedelta(seconds=LEASE_S)).isoformat())
    return q.transition(task_id, "RUNNING", _claim_token=token, dispatch_claim=claim)


def integration_lock(repo_root):
    """Repository-wide critical section for integration (one integrator at a time, across processes)."""
    return IdentityLock(common.state_dir() / ("integration_%s.lock" % hashlib.sha256(str(repo_root).lower().encode()).hexdigest()[:16]),
                        timeout=120, label="minimum-integration")
