"""Authenticated independent-review bridge for the OAC-011 read-only perimeter.

The server derives the current snapshot from catalog pins, donor bytes, candidate Git OID, persisted per-attempt
artifact/report/receipt and the live TaskQueue claim. A caller snapshot is never authority. Local HMAC is integrity,
not reviewer authenticity. F2 historical readback is diagnostic and does not authorize an effect.
"""
import hashlib
import json
import subprocess
import time
from pathlib import Path

from orchestrator_v1.core.identity_lock import IdentityLock

from . import common, loop, receipts

REVIEW_SCOPE = "independent_review"
REVIEW_SERVICE_IDS = frozenset({"vegeta"})
POSITIVE_VERDICTS = frozenset({"APPROVE"})
BINDING = ("oid", "git_oid", "mission_id", "task_id", "tenant_id", "artifact_sha256", "contract_sha256", "attempt",
           "claim_token_sha256", "report_sha256", "source_file_sha256", "code_sha256")
DECISION_FIELDS = BINDING + ("scope", "verdict", "reviewer", "implementer", "accepted", "consumed", "at", "decision_id")
PREPARED_NAME = "OAC_PR03_READONLY_KNOWLEDGE_01.json"
OAC011 = "OAC-011"
DONOR_ALLOWED = Path(r"C:\Users\User\ClaudeWork\NEXUS-RESEARCH\OAC01_EVIDENCE\state\candidates\minimum-loop\OAC-001.OAC-001-C1.json")


class ReviewRefused(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _closed(reason):
    return {"accepted": False, "reason": reason, "gate": "CLOSED", "execution_authorized": False}


def _lock_path():
    return common.state_dir() / "independent_review.lock"


def _attempt_path(mission_id, attempt):
    return common.state_dir() / "review_attempts" / mission_id / ("%s.json" % attempt)


def _attempt_dir(attempt):
    return common.state_dir() / "verified" / OAC011 / str(attempt)


def _decision_path():
    return common.state_dir() / "independent_reviews.jsonl"


def _consume_path():
    return common.state_dir() / "independent_review_consumes.jsonl"


def _complete_path(attempt):
    return common.state_dir() / "readonly_completions" / OAC011 / ("%s.json" % attempt)


def _receipt_path(attempt):
    return _attempt_dir(attempt) / "receipt_OAC-011-RO.json"


def _allowlist():
    rec = common.read_json(common.state_dir() / "review_allowlist.json", {}) or {}
    return rec.get("sessions") or []


def _validate_target(mission_id, attempt):
    if mission_id != OAC011 or type(attempt) is not int or isinstance(attempt, bool) or attempt < 1:
        raise ReviewRefused("REVIEW_TARGET_INVALID")


def prepared_oac011():
    path = loop.CATALOG_DIR / "prepared" / PREPARED_NAME
    rec = json.loads(path.read_text(encoding="utf-8"))
    if rec.get("mission_id") != OAC011:
        raise ReviewRefused("PREPARED_MISSION_MISMATCH")
    return rec


def candidate_git_oid():
    rc = subprocess.run(["git", "-C", str(loop.REPO_ROOT), "rev-parse", "HEAD"], capture_output=True, text=True)
    oid = (rc.stdout or "").strip()
    if rc.returncode != 0 or len(oid) != 40:
        raise ReviewRefused("CANDIDATE_OID_UNAVAILABLE")
    return oid


def _tenant_id():
    from jarvis_v1.principal_admission import _owner_scope
    return _owner_scope().tenant_id


def _require_live_claim(task_id, attempt, *, expected_digest=None, claimed_token=None):
    from jarvis_v1 import principal_admission as pa
    if task_id != loop.task_id_for(OAC011) or type(attempt) is not int or attempt < 1:
        raise ReviewRefused("REVIEW_TARGET_INVALID")
    try:
        q = loop.queue()
        task = q.get(task_id)
        token = (task.get("dispatch_claim") or {}).get("token")
        if not isinstance(token, str) or not token:
            raise ReviewRefused("LIVE_CLAIM_REQUIRED")
        if claimed_token is not None and claimed_token != token:
            raise ReviewRefused("CLAIM_MISMATCH")
        record, _ = pa._verify_claim(q, task_id, token, pa._owner_scope(), time.time())
        if int(record.get("dispatch_attempts") or 0) != attempt:
            raise ReviewRefused("CLAIM_ATTEMPT_MISMATCH")
        if (record.get("manifest") or {}).get("tenant_id") != _tenant_id():
            raise ReviewRefused("TENANT_MISMATCH")
        digest = receipts.digest(token.encode("utf-8"))
        if expected_digest is not None and digest != expected_digest:
            raise ReviewRefused("CLAIM_MISMATCH")
        if claimed_token is None and expected_digest is None:
            raise ReviewRefused("CLAIM_DIGEST_REQUIRED")
        return record, token, digest
    except ReviewRefused:
        raise
    except pa.AdmissionDenied as exc:
        raise ReviewRefused(exc.reason) from exc
    except Exception as exc:
        raise ReviewRefused("CLAIM_UNVERIFIABLE") from exc


def _read_donor(prepared):
    source = prepared.get("source") or {}
    donor = Path(source.get("path") or "")
    try:
        resolved = donor.resolve()
    except OSError:
        raise ReviewRefused("AUTHORIZED_SOURCE_MISSING")
    if resolved != DONOR_ALLOWED.resolve():
        raise ReviewRefused("SOURCE_OUT_OF_SCOPE")
    if not resolved.is_file():
        raise ReviewRefused("AUTHORIZED_SOURCE_MISSING")
    raw = resolved.read_bytes()
    source_sha = hashlib.sha256(raw).hexdigest()
    code = json.loads(raw.decode("utf-8")).get("code") or ""
    code_sha = hashlib.sha256(code.encode("utf-8")).hexdigest()
    if source_sha != source.get("source_file_sha256") or code_sha != source.get("code_sha256"):
        raise ReviewRefused("SOURCE_PIN_MISMATCH")
    return source_sha, code_sha


def prepare_readonly_attempt(attempt=1, *, claim_token=None):
    """Persist donor evidence for one attempt. Preparation alone never authorizes review or admission."""
    _validate_target(OAC011, attempt)
    if common.stop_requested():
        raise ReviewRefused("STOP_PRESENT")
    prepared = prepared_oac011()
    if prepared.get("execution_authorized") or prepared.get("admission_status") != "PREPARED_NOT_ADMITTED":
        raise ReviewRefused("OAC011_ADMISSION_STATE_INVALID")
    source_sha, code_sha = _read_donor(prepared)
    git_oid = candidate_git_oid()
    contract_sha = hashlib.sha256(json.dumps(prepared, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    task_id = loop.task_id_for(OAC011)
    tenant_id = _tenant_id()
    if claim_token is not None:
        _, token, claim_sha = _require_live_claim(task_id, attempt, claimed_token=claim_token)
        binding_kind = "LIVE_QUEUE"
    else:
        stored_live = common.read_json(_attempt_path(OAC011, attempt), None)
        if isinstance(stored_live, dict) and stored_live.get("binding_kind") == "LIVE_QUEUE":
            raise ReviewRefused("PREPARATION_CANNOT_REPLACE_LIVE_CLAIM")
        token, claim_sha, binding_kind = None, receipts.digest(b"PREPARATION_ONLY"), "PREPARATION_ONLY"
    artifact = {"mission_id": OAC011, "attempt": attempt, "code_sha256": code_sha, "source_file_sha256": source_sha,
                "git_oid": git_oid}
    report = {"mission_id": OAC011, "attempt": attempt, "kind": "READONLY_DONOR_REPORT",
              "code_sha256": code_sha, "source_file_sha256": source_sha, "git_oid": git_oid,
              "knowledge_promotion": False, "git_write": False}
    snapshot = {
        "oid": source_sha, "git_oid": git_oid, "mission_id": OAC011, "task_id": task_id, "tenant_id": tenant_id,
        "attempt": attempt, "artifact_sha256": receipts.digest(artifact), "contract_sha256": contract_sha,
        "claim_token_sha256": claim_sha, "report_sha256": receipts.digest(report), "implementer": "readonly-reader",
        "scope": REVIEW_SCOPE, "code_sha256": code_sha, "source_file_sha256": source_sha, "binding_kind": binding_kind,
        "state": "PREPARED",
    }
    adir = _attempt_dir(attempt)
    adir.mkdir(parents=True, exist_ok=True)
    common.atomic_write_json(adir / "artifact.json", artifact)
    common.atomic_write_json(adir / "report.json", report)
    if claim_sha:
        receipt = receipts.issue(
            mission_id=OAC011, microtask_id="OAC-011-RO", spec_sha256=contract_sha,
            tests_sha256=hashlib.sha256(b"readonly-donor-digest").hexdigest(), oracle_sha256=code_sha, attempt=attempt,
            author="readonly-reader", impl_msg_id="OAC-011-RO-%s" % attempt, code_sha256=code_sha,
            test_result_sha256=source_sha, oracle_result_sha256=code_sha, reviewer="readonly-preparer",
            review_msg_id="OAC-011-RO-%s-prep" % attempt, review_verdict="APPROVE", claim_token_sha256=claim_sha)
        common.atomic_write_json(_receipt_path(attempt), receipt)
    else:
        receipt = None
    common.atomic_write_json(_attempt_path(OAC011, attempt), snapshot)
    return {"snapshot": snapshot, "receipt": receipt, "admission_status": prepared["admission_status"],
            "execution_authorized": False}


def server_snapshot(mission_id, attempt, *, require_live_claim=False):
    """Revalidate persisted evidence. Authorization additionally requires a live TaskQueue claim."""
    _validate_target(mission_id, attempt)
    stored = common.read_json(_attempt_path(mission_id, attempt), None)
    if not isinstance(stored, dict):
        raise ReviewRefused("SERVER_SNAPSHOT_MISSING")
    if stored.get("task_id") != loop.task_id_for(OAC011) or stored.get("mission_id") != OAC011 or stored.get("attempt") != attempt:
        raise ReviewRefused("SERVER_SNAPSHOT_TARGET_MISMATCH")
    if require_live_claim:
        if stored.get("binding_kind") != "LIVE_QUEUE":
            raise ReviewRefused("PREPARATION_NOT_LIVE_CLAIM")
        _require_live_claim(stored["task_id"], attempt, expected_digest=stored.get("claim_token_sha256"))
    prepared = prepared_oac011()
    contract_sha = hashlib.sha256(json.dumps(prepared, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    if stored.get("contract_sha256") != contract_sha:
        raise ReviewRefused("CURRENT_CONTRACT_MISMATCH")
    source_sha, code_sha = _read_donor(prepared)
    git_oid = candidate_git_oid()
    if (stored.get("source_file_sha256") != source_sha or stored.get("code_sha256") != code_sha
            or stored.get("oid") != source_sha or stored.get("git_oid") != git_oid):
        raise ReviewRefused("SERVER_SOURCE_BINDING_MISMATCH")
    if stored.get("tenant_id") != _tenant_id():
        raise ReviewRefused("TENANT_MISMATCH")
    artifact = common.read_json(_attempt_dir(attempt) / "artifact.json", None)
    report = common.read_json(_attempt_dir(attempt) / "report.json", None)
    if not artifact or not report:
        raise ReviewRefused("PERSISTED_EVIDENCE_MISSING")
    if receipts.digest(artifact) != stored.get("artifact_sha256") or receipts.digest(report) != stored.get("report_sha256"):
        raise ReviewRefused("PERSISTED_EVIDENCE_MISMATCH")
    if stored.get("binding_kind") == "LIVE_QUEUE":
        receipt = common.read_json(_receipt_path(attempt), None)
        if not receipt:
            raise ReviewRefused("PERSISTED_EVIDENCE_MISSING")
        if receipt.get("attempt") != attempt or receipt.get("claim_token_sha256") != stored.get("claim_token_sha256"):
            raise ReviewRefused("RECEIPT_ATTEMPT_MISMATCH")
        try:
            receipts.verify(receipt, expected={"mission_id": OAC011, "attempt": attempt,
                                               "claim_token_sha256": stored.get("claim_token_sha256"),
                                               "code_sha256": code_sha, "spec_sha256": contract_sha})
        except receipts.ReceiptRejected as e:
            raise ReviewRefused("RECEIPT_" + e.reason)
    elif stored.get("binding_kind") != "PREPARATION_ONLY":
        raise ReviewRefused("BINDING_KIND_INVALID")
    return stored


def admit_reviewer(*, session_token=None, decode=None, delegation_secret=None, store=None, kinds=None):
    from jarvis_v1.principal_admission import admit_from_session, AdmissionDenied
    from jarvis_v1 import service_delegation as sd
    kinds = tuple(kinds or (REVIEW_SCOPE,))
    try:
        if session_token:
            if not callable(decode):
                raise ReviewRefused("SESSION_DECODE_REQUIRED")
            return admit_from_session(session_token, decode, kinds=kinds)
        if delegation_secret:
            store = store or sd.DelegationStore.from_environment()
            principal = sd.admit_from_delegation(store, delegation_secret, queue=loop.queue(), kinds=kinds)
            if not principal.task_id:
                raise ReviewRefused("DELEGATION_NOT_TASK_BOUND")
            return principal
    except AdmissionDenied as e:
        raise ReviewRefused(e.reason)
    raise ReviewRefused("REVIEWER_NOT_ADMITTED")


def _session_allowed(principal, snapshot):
    for entry in _allowlist():
        if isinstance(entry, str) and entry == principal.subject_id:
            return False
        if isinstance(entry, dict) and entry.get("subject_id") == principal.subject_id:
            return (entry.get("task_id") == snapshot.get("task_id") and entry.get("tenant_id") == snapshot.get("tenant_id")
                    and entry.get("scope") == REVIEW_SCOPE)
    return False


def _reviewer_allowed(principal, snapshot=None):
    from jarvis_v1.principal_admission import AdmittedPrincipal, AdmissionDenied, PROOF_SESSION, PROOF_TASK_CLAIM
    if not isinstance(principal, AdmittedPrincipal):
        return _closed("REVIEWER_NOT_ADMITTED")
    try:
        principal.check(full=True)
    except AdmissionDenied as e:
        return _closed(e.reason)
    subject = str(principal.subject or "").lower()
    service_id = str(principal.service_id or "").lower()
    if principal.proof_kind == PROOF_TASK_CLAIM or principal.policy_class == "owner" or subject in (
            "jarvis", "producer", "agent-a", "agent-b", "owner"):
        return _closed("REVIEWER_NOT_INDEPENDENT")
    if principal.proof_kind == "SERVICE_DELEGATION":
        if service_id not in REVIEW_SERVICE_IDS:
            return _closed("REVIEWER_ROLE_NOT_AUTHORIZED")
        if not principal.task_id:
            return _closed("DELEGATION_NOT_TASK_BOUND")
        if snapshot and principal.task_id != snapshot.get("task_id"):
            return _closed("REVIEW_TASK_MISMATCH")
        if principal.tenant_id != _tenant_id():
            return _closed("TENANT_MISMATCH")
    elif principal.proof_kind != PROOF_SESSION:
        return _closed("REVIEWER_ROLE_NOT_AUTHORIZED")
    elif snapshot and not _session_allowed(principal, snapshot):
        return _closed("REVIEWER_ROLE_NOT_AUTHORIZED")
    if REVIEW_SCOPE not in (principal.requested_kinds or ()):
        return _closed("REVIEW_SCOPE_NOT_GRANTED")
    return None


def _read_jsonl_strict(path):
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            raise ReviewRefused("REVIEW_JOURNAL_CORRUPT")
        if not isinstance(rec, dict):
            raise ReviewRefused("REVIEW_JOURNAL_CORRUPT")
        out.append(rec)
    return out


def _consume_for(decision_id):
    found = None
    for rec in _read_jsonl_strict(_consume_path()):
        if rec.get("decision_id") != decision_id:
            continue
        body = {k: rec.get(k) for k in rec if k != "consume_mac"}
        try:
            receipts.verify_local_mac(body, rec.get("consume_mac"))
        except receipts.ReceiptRejected:
            raise ReviewRefused("CONSUME_JOURNAL_CORRUPT")
        if found and (found.get("consumer") != rec.get("consumer") or found.get("claim_token_sha256") != rec.get("claim_token_sha256")):
            raise ReviewRefused("CONSUME_JOURNAL_CONFLICT")
        found = rec
    return found


def readback_decision(mission_id, attempt, task_id=None, claim_token_sha256=None):
    found = None
    for rec in _read_jsonl_strict(_decision_path()):
        if rec.get("mission_id") != mission_id or rec.get("attempt") != attempt:
            continue
        if task_id and rec.get("task_id") != task_id:
            continue
        if claim_token_sha256 and rec.get("claim_token_sha256") != claim_token_sha256:
            continue
        if found and (found.get("decision_id") != rec.get("decision_id") or found.get("decision_mac") != rec.get("decision_mac")):
            raise ReviewRefused("REVIEW_JOURNAL_CONFLICT")
        found = dict(rec)
    if not found:
        return None
    consume = _consume_for(found.get("decision_id"))
    found["consumed"] = bool(consume)
    if consume:
        found["consumed_at"] = consume.get("at")
        found["consumer"] = consume.get("consumer")
    return found


def decision_authentic(rec, snapshot):
    if not isinstance(rec, dict) or not rec.get("accepted") or rec.get("verdict") not in POSITIVE_VERDICTS:
        return False
    body = {k: rec.get(k) for k in DECISION_FIELDS if k != "consumed"}
    body["consumed"] = False
    try:
        receipts.verify_local_mac(body, rec.get("decision_mac"))
    except receipts.ReceiptRejected:
        return False
    if any(rec.get(k) in (None, "") for k in BINDING):
        return False
    for key in BINDING:
        if rec.get(key) != snapshot.get(key):
            return False
    return rec.get("scope") == REVIEW_SCOPE and rec.get("implementer") == snapshot.get("implementer")


def f2_readback(mission_id, attempt):
    """Historical diagnostic readback. Integrity is not effect authorization."""
    if common.stop_requested():
        return _closed("STOP_PRESENT")
    try:
        _validate_target(mission_id, attempt)
        snapshot = server_snapshot(mission_id, attempt)
        rec = readback_decision(mission_id, attempt, snapshot.get("task_id"), snapshot.get("claim_token_sha256"))
    except ReviewRefused as e:
        return _closed(e.reason)
    receipt = common.read_json(_receipt_path(attempt), None)
    if snapshot.get("binding_kind") == "LIVE_QUEUE" and (not receipt or receipt.get("attempt") != attempt):
        return _closed("F2_RECEIPT_MISSING")
    if rec and not decision_authentic(rec, snapshot):
        return _closed("F2_DECISION_NOT_AUTHENTIC")
    return {"accepted": bool(rec), "gate": "CLOSED", "execution_authorized": False, "historical_only": True,
            "review_recorded": bool(rec), "review_consumed": bool(rec and rec.get("consumed")),
            "decision": rec, "receipt": receipt, "snapshot": {k: snapshot.get(k) for k in BINDING},
            "attempt": attempt, "state": "REVIEW_CONSUMED_FOR_THIS_ATTEMPT" if rec and rec.get("consumed")
            else ("REVIEW_RECORDED_NOT_AUTHORIZING" if rec else "PREPARED")}


def current_authorization(principal, mission_id, attempt):
    """Current authority requires a consumed decision, live claim, STOP clear and a freshly revalidated principal."""
    if common.stop_requested():
        return _closed("STOP_PRESENT")
    try:
        snapshot = server_snapshot(mission_id, attempt, require_live_claim=True)
    except ReviewRefused as e:
        return _closed(e.reason)
    denied = _reviewer_allowed(principal, snapshot)
    if denied:
        return denied
    rec = readback_decision(mission_id, attempt, snapshot.get("task_id"), snapshot.get("claim_token_sha256"))
    if not decision_authentic(rec, snapshot) or not rec.get("consumed"):
        return _closed("REVIEW_NOT_CONSUMED")
    reviewer = rec.get("reviewer") or {}
    if reviewer.get("proof_id") != principal.proof_id or reviewer.get("subject") != principal.subject:
        return _closed("REVIEW_CONSUMER_MISMATCH")
    return {"accepted": True, "reason": None, "gate": "OPEN_FOR_THIS_ATTEMPT", "execution_authorized": True,
            "decision": rec, "attempt": attempt, "state": "REVIEW_CONSUMED_FOR_THIS_ATTEMPT"}


def submit_review(principal, record):
    """Record a bound review. Recording is not consumption and does not authorize execution."""
    if common.stop_requested():
        return _closed("STOP_PRESENT")
    denied = _reviewer_allowed(principal)
    if denied:
        return denied
    if not isinstance(record, dict) or any(record.get(k) in (None, "") for k in BINDING + ("scope", "verdict")):
        return _closed("REVIEW_BINDING_INCOMPLETE")
    try:
        _validate_target(record.get("mission_id"), record.get("attempt"))
        snapshot = server_snapshot(record["mission_id"], record["attempt"], require_live_claim=True)
    except ReviewRefused as e:
        return _closed(e.reason)
    denied = _reviewer_allowed(principal, snapshot)
    if denied:
        return denied
    if record.get("scope") != REVIEW_SCOPE:
        return _closed("REVIEW_SCOPE_MISMATCH")
    verdict = str(record.get("verdict") or "").upper()
    if verdict.startswith("ACCEPT"):
        return _closed("TEXTUAL_ACCEPT_REFUSED")
    if verdict not in POSITIVE_VERDICTS:
        return _closed("VERDICT_NOT_POSITIVE")
    for key in BINDING:
        if record.get(key) != snapshot.get(key):
            return _closed("REVIEW_PROVENANCE_MISMATCH:" + key)
    subject = str(principal.subject or "").lower()
    service_id = str(principal.service_id or "").lower()
    if snapshot.get("implementer", "").lower() in (subject, service_id, "service:" + service_id):
        return _closed("REVIEWER_IS_IMPLEMENTER")
    with IdentityLock(_lock_path(), timeout=10.0, label="independent-review"):
        if common.stop_requested():
            return _closed("STOP_PRESENT")
        denied = _reviewer_allowed(principal, snapshot)
        if denied:
            return denied
        try:
            if server_snapshot(record["mission_id"], record["attempt"], require_live_claim=True) != snapshot:
                return _closed("REVIEW_SNAPSHOT_CHANGED")
        except ReviewRefused as exc:
            return _closed(exc.reason)
        existing = readback_decision(snapshot["mission_id"], snapshot["attempt"], snapshot["task_id"],
                                     snapshot["claim_token_sha256"])
        if existing:
            reviewer = existing.get("reviewer") or {}
            if (decision_authentic(existing, snapshot) and existing.get("verdict") == verdict
                    and reviewer.get("proof_id") == principal.proof_id and reviewer.get("subject") == principal.subject):
                return {"accepted": True, "reason": None, "gate": "CLOSED", "execution_authorized": False,
                        "decision": existing, "f2": existing, "idempotent": True,
                        "state": "REVIEW_RECORDED_NOT_AUTHORIZING"}
            return _closed("REVIEW_REPLAY_CONFLICT")
        decision = {k: snapshot[k] for k in BINDING}
        decision.update({"scope": REVIEW_SCOPE, "verdict": verdict, "reviewer": principal.describe(),
                         "implementer": snapshot["implementer"], "accepted": True, "consumed": False,
                         "at": common.now_iso(),
                         "decision_id": receipts.digest({"attempt": snapshot["attempt"], "claim": snapshot["claim_token_sha256"],
                                                         "proof": principal.proof_id, "at": common.now_iso()})})
        mac_body = {k: decision[k] for k in DECISION_FIELDS}
        decision["decision_mac"] = receipts.local_mac(mac_body)
        common.append_jsonl(_decision_path(), decision)
        readback = readback_decision(snapshot["mission_id"], snapshot["attempt"], snapshot["task_id"],
                                     snapshot["claim_token_sha256"])
        if not decision_authentic(readback, snapshot) or readback.get("decision_mac") != decision["decision_mac"]:
            return _closed("F2_READBACK_FAILED")
        return {"accepted": True, "reason": None, "gate": "CLOSED", "execution_authorized": False,
                "decision": decision, "f2": readback, "idempotent": False, "state": "REVIEW_RECORDED_NOT_AUTHORIZING"}


def consume_review(principal, mission_id, attempt):
    """Consume once. Recheck STOP, principal, live claim and snapshot inside the lock. Append-only consume event."""
    if common.stop_requested():
        return _closed("STOP_PRESENT")
    try:
        _validate_target(mission_id, attempt)
        snapshot = server_snapshot(mission_id, attempt, require_live_claim=True)
    except ReviewRefused as e:
        return _closed(e.reason)
    denied = _reviewer_allowed(principal, snapshot)
    if denied:
        return denied
    with IdentityLock(_lock_path(), timeout=10.0, label="independent-review"):
        if common.stop_requested():
            return _closed("STOP_PRESENT")
        denied = _reviewer_allowed(principal, snapshot)
        if denied:
            return denied
        try:
            if server_snapshot(mission_id, attempt, require_live_claim=True) != snapshot:
                return _closed("REVIEW_SNAPSHOT_CHANGED")
        except ReviewRefused as exc:
            return _closed(exc.reason)
        rec = readback_decision(mission_id, attempt, snapshot.get("task_id"), snapshot.get("claim_token_sha256"))
        if not decision_authentic(rec, snapshot):
            return _closed("F2_DECISION_NOT_AUTHENTIC")
        reviewer = rec.get("reviewer") or {}
        if reviewer.get("proof_id") != principal.proof_id or reviewer.get("subject") != principal.subject:
            return _closed("REVIEW_CONSUMER_MISMATCH")
        if rec.get("consumed"):
            return {"accepted": True, "reason": None, "gate": "CLOSED", "execution_authorized": False,
                    "decision": rec, "f2": rec, "idempotent": True, "state": "REVIEW_CONSUMED_FOR_THIS_ATTEMPT"}
        event = {"decision_id": rec["decision_id"], "mission_id": mission_id, "attempt": attempt,
                 "task_id": snapshot["task_id"], "claim_token_sha256": snapshot["claim_token_sha256"],
                 "consumer": principal.describe(), "at": common.now_iso()}
        event["consume_mac"] = receipts.local_mac(event)
        common.append_jsonl(_consume_path(), event)
        readback = readback_decision(mission_id, attempt, snapshot.get("task_id"), snapshot.get("claim_token_sha256"))
        if not readback or not readback.get("consumed"):
            return _closed("F2_READBACK_FAILED")
        return {"accepted": True, "reason": None, "gate": "CLOSED", "execution_authorized": False,
                "decision": readback, "f2": readback, "idempotent": False, "state": "REVIEW_CONSUMED_FOR_THIS_ATTEMPT"}


def _completion_authentic(rec, attempt, digest):
    if not isinstance(rec, dict) or rec.get("state") != "COMPLETED_READ_ONLY":
        return False
    if rec.get("attempt") != attempt or rec.get("claim_token_sha256") != digest or rec.get("mission_id") != OAC011:
        return False
    body = {k: rec.get(k) for k in rec if k != "mac"}
    try:
        receipts.verify_local_mac(body, rec.get("mac"))
    except receipts.ReceiptRejected:
        return False
    return rec.get("git_write") is False and rec.get("knowledge_promotion") is False


def complete_readonly(principal, claim_token):
    """Terminal read-only completion for the current attempt. No Git write and no Knowledge promotion."""
    if common.stop_requested():
        return _closed("STOP_PRESENT")
    try:
        task = loop.queue().get(loop.task_id_for(OAC011))
        attempt = int(task.get("dispatch_attempts") or 0)
        existing = common.read_json(_complete_path(attempt), None)
        digest = receipts.digest(claim_token.encode("utf-8")) if isinstance(claim_token, str) and claim_token else None
        if task.get("state") == "COMPLETED" and _completion_authentic(existing, attempt, digest):
            return {"accepted": True, "idempotent": True, "outcome": "COMPLETED_READ_ONLY", "attempt": attempt,
                    "execution_authorized": False, "gate": "CLOSED", "completion": existing}
        record, token, digest = _require_live_claim(loop.task_id_for(OAC011), attempt, claimed_token=claim_token)
    except ReviewRefused as e:
        return _closed(e.reason)
    except Exception:
        return _closed("CLAIM_UNVERIFIABLE")
    with IdentityLock(_lock_path(), timeout=10.0, label="independent-review"):
        if common.stop_requested():
            return _closed("STOP_PRESENT")
        try:
            _require_live_claim(loop.task_id_for(OAC011), attempt, claimed_token=token)
        except ReviewRefused as e:
            return _closed(e.reason)
        existing = common.read_json(_complete_path(attempt), None)
        if _completion_authentic(existing, attempt, digest):
            try:
                if loop.queue().get(loop.task_id_for(OAC011)).get("state") != "COMPLETED":
                    loop.queue().transition(loop.task_id_for(OAC011), "COMPLETED", _claim_token=token,
                                            minimum_result={"outcome": "COMPLETED_READ_ONLY", "attempt": attempt})
            except Exception:
                return _closed("QUEUE_COMPLETION_REFUSED")
            return {"accepted": True, "idempotent": True, "outcome": "COMPLETED_READ_ONLY", "attempt": attempt,
                    "execution_authorized": False, "gate": "CLOSED", "completion": existing}
        auth = current_authorization(principal, OAC011, attempt)
        if not auth.get("execution_authorized"):
            return auth
        if common.stop_requested():
            return _closed("STOP_PRESENT")
        completion = {"mission_id": OAC011, "attempt": attempt, "task_id": loop.task_id_for(OAC011),
                      "claim_token_sha256": digest, "decision_id": auth["decision"]["decision_id"],
                      "state": "COMPLETED_READ_ONLY", "git_write": False, "knowledge_promotion": False,
                      "at": common.now_iso()}
        completion["mac"] = receipts.local_mac(completion)
        common.atomic_write_json(_complete_path(attempt), completion)
        try:
            loop.queue().transition(loop.task_id_for(OAC011), "COMPLETED", _claim_token=token,
                                    minimum_result={"outcome": "COMPLETED_READ_ONLY", "attempt": attempt})
        except Exception:
            return _closed("QUEUE_COMPLETION_REFUSED")
        return {"accepted": True, "idempotent": False, "outcome": "COMPLETED_READ_ONLY", "attempt": attempt,
                "completion": completion, "execution_authorized": False, "gate": "CLOSED"}


def reconcile_readonly_completion(claim_token):
    """Recovery: a durable completion is applied once; an incomplete terminal record stays CLOSED."""
    try:
        task = loop.queue().get(loop.task_id_for(OAC011))
        attempt = int(task.get("dispatch_attempts") or 0)
        rec = common.read_json(_complete_path(attempt), None)
        digest = receipts.digest(claim_token.encode("utf-8")) if isinstance(claim_token, str) and claim_token else None
        if task.get("state") == "COMPLETED":
            if _completion_authentic(rec, attempt, digest):
                return {"accepted": True, "idempotent": True, "outcome": "COMPLETED_READ_ONLY", "attempt": attempt,
                        "completion": rec, "gate": "CLOSED", "execution_authorized": False}
            return _closed("COMPLETION_INCOMPLETE")
        _, token, digest = _require_live_claim(loop.task_id_for(OAC011), attempt, claimed_token=claim_token)
    except ReviewRefused as e:
        return _closed(e.reason)
    except Exception:
        return _closed("CLAIM_UNVERIFIABLE")
    rec = common.read_json(_complete_path(attempt), None)
    if not rec:
        if task.get("state") == "COMPLETED":
            return _closed("COMPLETION_INCOMPLETE")
        return _closed("COMPLETION_ABSENT")
    if not _completion_authentic(rec, attempt, digest):
        return _closed("COMPLETION_NOT_AUTHENTIC")
    if task.get("state") != "COMPLETED":
        try:
            loop.queue().transition(loop.task_id_for(OAC011), "COMPLETED", _claim_token=token,
                                    minimum_result={"outcome": "COMPLETED_READ_ONLY", "attempt": attempt})
        except Exception:
            return _closed("QUEUE_COMPLETION_REFUSED")
    return {"accepted": True, "idempotent": True, "outcome": "COMPLETED_READ_ONLY", "attempt": attempt,
            "completion": rec, "gate": "CLOSED", "execution_authorized": False}


def run_readonly_coordinator(claim_token):
    """Existing coordinator entry for OAC-011 read-only. Does not admit the mission or write Git/Knowledge."""
    if common.stop_requested():
        return {"task_id": loop.task_id_for(OAC011), "outcome": "STOPPED", "reason": "STOP_PRESENT"}
    try:
        task = loop.queue().get(loop.task_id_for(OAC011))
        attempt = int(task.get("dispatch_attempts") or 0)
        _require_live_claim(loop.task_id_for(OAC011), attempt, claimed_token=claim_token)
        prepared = prepare_readonly_attempt(attempt, claim_token=claim_token)
    except ReviewRefused as e:
        return {"task_id": loop.task_id_for(OAC011), "outcome": "BLOCKED", "reason": e.reason}
    f2 = f2_readback(OAC011, attempt)
    if not f2.get("review_consumed"):
        return {"task_id": loop.task_id_for(OAC011), "outcome": "AWAITING_AUTHENTICATED_REVIEW",
                "attempt": attempt, "snapshot": prepared["snapshot"], "f2": f2, "execution_authorized": False}
    return {"task_id": loop.task_id_for(OAC011), "outcome": "REVIEW_CONSUMED_AWAITING_COMPLETION",
            "attempt": attempt, "f2": f2, "execution_authorized": False}
