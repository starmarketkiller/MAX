"""Authenticated independent-review bridge for the OAC-011 read-only perimeter.

The server derives the current snapshot from catalog pins, donor bytes, persisted artifact/report/receipt and claim.
A caller-supplied snapshot is never authority. Local HMAC is integrity inside one state directory, not reviewer
authenticity. Authenticity is an AdmittedPrincipal revalidated at submit and at consume. No credential is invented here.
"""
import hashlib
import json
import secrets
from pathlib import Path

from orchestrator_v1.core.identity_lock import IdentityLock

from . import common, loop, receipts

REVIEW_SCOPE = "independent_review"
REVIEW_SERVICE_IDS = frozenset({"vegeta"})
POSITIVE_VERDICTS = frozenset({"APPROVE"})
BINDING = ("oid", "mission_id", "task_id", "artifact_sha256", "contract_sha256", "attempt",
           "claim_token_sha256", "report_sha256")
DECISION_FIELDS = BINDING + ("scope", "verdict", "reviewer", "implementer", "accepted", "consumed", "at")
PREPARED_NAME = "OAC_PR03_READONLY_KNOWLEDGE_01.json"
OAC011 = "OAC-011"


class ReviewRefused(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _closed(reason):
    return {"accepted": False, "reason": reason, "gate": "CLOSED"}


def _lock_path():
    return common.state_dir() / "independent_review.lock"


def _attempt_path(mission_id, attempt):
    return common.state_dir() / "review_attempts" / mission_id / ("%s.json" % attempt)


def _decision_path():
    return common.state_dir() / "independent_reviews.jsonl"


def _receipt_path(mission_id, microtask_id):
    return common.state_dir() / "verified" / mission_id / ("receipt_" + microtask_id + ".json")


def _allowlist():
    rec = common.read_json(common.state_dir() / "review_allowlist.json", {}) or {}
    sessions = rec.get("sessions") or []
    return frozenset(str(x) for x in sessions if x)


def prepared_oac011():
    path = loop.CATALOG_DIR / "prepared" / PREPARED_NAME
    rec = json.loads(path.read_text(encoding="utf-8"))
    if rec.get("mission_id") != OAC011:
        raise ReviewRefused("PREPARED_MISSION_MISMATCH")
    return rec


def prepare_readonly_attempt(attempt=1):
    """Read the immutable donor, persist artifact/report/receipt and the server snapshot. Does not admit OAC-011."""
    if common.stop_requested():
        raise ReviewRefused("STOP_PRESENT")
    prepared = prepared_oac011()
    if prepared.get("execution_authorized") or prepared.get("admission_status") != "PREPARED_NOT_ADMITTED":
        raise ReviewRefused("OAC011_ADMISSION_STATE_INVALID")
    source = prepared.get("source") or {}
    donor = Path(source.get("path") or "")
    if not donor.is_file():
        raise ReviewRefused("AUTHORIZED_SOURCE_MISSING")
    raw = donor.read_bytes()
    source_sha = hashlib.sha256(raw).hexdigest()
    code = json.loads(raw.decode("utf-8")).get("code") or ""
    code_sha = hashlib.sha256(code.encode("utf-8")).hexdigest()
    if source_sha != source.get("source_file_sha256") or code_sha != source.get("code_sha256"):
        raise ReviewRefused("SOURCE_PIN_MISMATCH")
    contract_sha = hashlib.sha256(json.dumps(prepared, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    artifact = {"mission_id": OAC011, "attempt": attempt, "code_sha256": code_sha, "source_file_sha256": source_sha}
    report = {"mission_id": OAC011, "attempt": attempt, "kind": "READONLY_DONOR_REPORT",
              "code_sha256": code_sha, "source_file_sha256": source_sha, "knowledge_promotion": False, "git_write": False}
    artifact_sha = receipts.digest(artifact)
    report_sha = receipts.digest(report)
    claim_token = secrets.token_hex(16)
    claim_sha = receipts.digest(claim_token.encode("utf-8"))
    task_id = loop.task_id_for(OAC011)
    snapshot = {
        "oid": source_sha, "mission_id": OAC011, "task_id": task_id, "attempt": attempt,
        "artifact_sha256": artifact_sha, "contract_sha256": contract_sha, "claim_token_sha256": claim_sha,
        "report_sha256": report_sha, "implementer": "readonly-reader", "scope": REVIEW_SCOPE,
        "code_sha256": code_sha, "source_file_sha256": source_sha,
    }
    vdir = common.state_dir() / "verified" / OAC011
    vdir.mkdir(parents=True, exist_ok=True)
    common.atomic_write_json(vdir / "artifact.json", artifact)
    common.atomic_write_json(vdir / "report.json", report)
    receipt = receipts.issue(
        mission_id=OAC011, microtask_id="OAC-011-RO", spec_sha256=contract_sha,
        tests_sha256=hashlib.sha256(b"readonly-donor-digest").hexdigest(), oracle_sha256=code_sha, attempt=attempt,
        author="readonly-reader", impl_msg_id="OAC-011-RO-%s" % attempt, code_sha256=code_sha,
        test_result_sha256=source_sha, oracle_result_sha256=code_sha, reviewer="readonly-preparer",
        review_msg_id="OAC-011-RO-%s-prep" % attempt, review_verdict="APPROVE", claim_token_sha256=claim_sha)
    common.atomic_write_json(_receipt_path(OAC011, "OAC-011-RO"), receipt)
    common.atomic_write_json(_attempt_path(OAC011, attempt), snapshot)
    return {"snapshot": snapshot, "receipt": receipt, "admission_status": prepared["admission_status"]}


def server_snapshot(mission_id, attempt):
    """Authoritative current binding. Never taken from the caller."""
    stored = common.read_json(_attempt_path(mission_id, attempt), None)
    if not isinstance(stored, dict):
        raise ReviewRefused("SERVER_SNAPSHOT_MISSING")
    if mission_id == OAC011:
        prepared = prepared_oac011()
        source = prepared.get("source") or {}
        donor = Path(source.get("path") or "")
        if not donor.is_file():
            raise ReviewRefused("AUTHORIZED_SOURCE_MISSING")
        raw = donor.read_bytes()
        source_sha = hashlib.sha256(raw).hexdigest()
        code_sha = hashlib.sha256((json.loads(raw.decode("utf-8")).get("code") or "").encode("utf-8")).hexdigest()
        if source_sha != source.get("source_file_sha256") or code_sha != source.get("code_sha256"):
            raise ReviewRefused("SOURCE_PIN_MISMATCH")
        artifact = common.read_json(common.state_dir() / "verified" / OAC011 / "artifact.json", None)
        report = common.read_json(common.state_dir() / "verified" / OAC011 / "report.json", None)
        receipt = common.read_json(_receipt_path(OAC011, "OAC-011-RO"), None)
        if not artifact or not report or not receipt:
            raise ReviewRefused("PERSISTED_EVIDENCE_MISSING")
        if receipts.digest(artifact) != stored.get("artifact_sha256") or receipts.digest(report) != stored.get("report_sha256"):
            raise ReviewRefused("PERSISTED_EVIDENCE_MISMATCH")
        if receipt.get("attempt") != attempt or receipt.get("claim_token_sha256") != stored.get("claim_token_sha256"):
            raise ReviewRefused("RECEIPT_ATTEMPT_MISMATCH")
        try:
            receipts.verify(receipt, expected={"mission_id": OAC011, "attempt": attempt,
                                               "claim_token_sha256": stored.get("claim_token_sha256"),
                                               "code_sha256": code_sha})
        except receipts.ReceiptRejected as e:
            raise ReviewRefused("RECEIPT_" + e.reason)
    live = _live_claim(stored.get("task_id"))
    if live and live != stored.get("claim_token_sha256"):
        raise ReviewRefused("CLAIM_MISMATCH")
    return stored


def _live_claim(task_id):
    if not task_id:
        return None
    try:
        rec = loop.queue().get(task_id)
    except Exception:
        return None
    token = ((rec.get("dispatch_claim") or {}).get("token"))
    if not token:
        return None
    return receipts.digest(token.encode("utf-8") if isinstance(token, str) else token)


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
            return sd.admit_from_delegation(store, delegation_secret, kinds=kinds)
    except AdmissionDenied as e:
        raise ReviewRefused(e.reason)
    raise ReviewRefused("REVIEWER_NOT_ADMITTED")


def _reviewer_allowed(principal):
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
    elif principal.proof_kind != PROOF_SESSION or principal.subject_id not in _allowlist():
        return _closed("REVIEWER_ROLE_NOT_AUTHORIZED")
    if REVIEW_SCOPE not in (principal.requested_kinds or ()):
        return _closed("REVIEW_SCOPE_NOT_GRANTED")
    return None


def _read_decisions():
    path = _decision_path()
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def readback_decision(mission_id, attempt, task_id=None, claim_token_sha256=None):
    found = None
    for rec in _read_decisions():
        if rec.get("mission_id") != mission_id or rec.get("attempt") != attempt:
            continue
        if task_id and rec.get("task_id") != task_id:
            continue
        if claim_token_sha256 and rec.get("claim_token_sha256") != claim_token_sha256:
            continue
        found = rec
    return found


def decision_authentic(rec, snapshot):
    if not isinstance(rec, dict) or not rec.get("accepted") or rec.get("verdict") not in POSITIVE_VERDICTS:
        return False
    body = {k: rec.get(k) for k in DECISION_FIELDS}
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
    """Authentic F2: persisted decision and receipt for the same attempt, rechecked against the server snapshot."""
    if common.stop_requested():
        return _closed("STOP_PRESENT")
    try:
        snapshot = server_snapshot(mission_id, attempt)
    except ReviewRefused as e:
        return _closed(e.reason)
    rec = readback_decision(mission_id, attempt, snapshot.get("task_id"), snapshot.get("claim_token_sha256"))
    receipt = common.read_json(_receipt_path(mission_id, "OAC-011-RO" if mission_id == OAC011 else ""), None)
    if not decision_authentic(rec, snapshot):
        return _closed("F2_DECISION_NOT_AUTHENTIC")
    if not receipt or receipt.get("attempt") != attempt:
        return _closed("F2_RECEIPT_MISSING")
    return {"accepted": True, "gate": "OPEN_FOR_THIS_ATTEMPT", "decision": rec, "receipt": receipt,
            "snapshot": {k: snapshot.get(k) for k in BINDING}, "attempt": attempt}


def submit_review(principal, record):
    """Accept a bound review. Caller current/snapshot is ignored. Textual ACCEPT is never authority."""
    if common.stop_requested():
        return _closed("STOP_PRESENT")
    denied = _reviewer_allowed(principal)
    if denied:
        return denied
    if not isinstance(record, dict) or any(record.get(k) in (None, "") for k in BINDING + ("scope", "verdict")):
        return _closed("REVIEW_BINDING_INCOMPLETE")
    if record.get("scope") != REVIEW_SCOPE:
        return _closed("REVIEW_SCOPE_MISMATCH")
    verdict = str(record.get("verdict") or "").upper()
    if verdict.startswith("ACCEPT"):
        return _closed("TEXTUAL_ACCEPT_REFUSED")
    if verdict not in POSITIVE_VERDICTS:
        return _closed("VERDICT_NOT_POSITIVE")
    try:
        snapshot = server_snapshot(record["mission_id"], record["attempt"])
    except ReviewRefused as e:
        return _closed(e.reason)
    for key in BINDING:
        if record.get(key) != snapshot.get(key):
            return _closed("REVIEW_PROVENANCE_MISMATCH:" + key)
    if principal.task_id and principal.task_id != snapshot.get("task_id"):
        return _closed("REVIEW_TASK_MISMATCH")
    subject = str(principal.subject or "").lower()
    service_id = str(principal.service_id or "").lower()
    if snapshot.get("implementer", "").lower() in (subject, service_id, "service:" + service_id):
        return _closed("REVIEWER_IS_IMPLEMENTER")
    with IdentityLock(_lock_path(), timeout=10.0, label="independent-review"):
        existing = readback_decision(snapshot["mission_id"], snapshot["attempt"], snapshot["task_id"],
                                     snapshot["claim_token_sha256"])
        if existing:
            if decision_authentic(existing, snapshot) and existing.get("verdict") == verdict:
                return {"accepted": True, "reason": None, "gate": "OPEN_FOR_THIS_ATTEMPT",
                        "decision": existing, "f2": existing, "idempotent": True}
            return _closed("REVIEW_REPLAY_CONFLICT")
        decision = {k: snapshot[k] for k in BINDING}
        decision.update({"scope": REVIEW_SCOPE, "verdict": verdict, "reviewer": principal.describe(),
                         "implementer": snapshot["implementer"], "accepted": True, "consumed": False,
                         "at": common.now_iso()})
        decision["decision_mac"] = receipts.local_mac({k: decision[k] for k in DECISION_FIELDS})
        common.append_jsonl(_decision_path(), decision)
        readback = readback_decision(snapshot["mission_id"], snapshot["attempt"], snapshot["task_id"],
                                     snapshot["claim_token_sha256"])
        if not decision_authentic(readback, snapshot) or readback.get("decision_mac") != decision["decision_mac"]:
            return _closed("F2_READBACK_FAILED")
        return {"accepted": True, "reason": None, "gate": "OPEN_FOR_THIS_ATTEMPT",
                "decision": decision, "f2": readback, "idempotent": False}


def consume_review(principal, mission_id, attempt):
    """Consume once. Recheck STOP, principal, snapshot and replay. Same decision is idempotent."""
    if common.stop_requested():
        return _closed("STOP_PRESENT")
    denied = _reviewer_allowed(principal)
    if denied:
        return denied
    try:
        snapshot = server_snapshot(mission_id, attempt)
    except ReviewRefused as e:
        return _closed(e.reason)
    with IdentityLock(_lock_path(), timeout=10.0, label="independent-review"):
        rec = readback_decision(mission_id, attempt, snapshot.get("task_id"), snapshot.get("claim_token_sha256"))
        if not decision_authentic(rec, snapshot):
            return _closed("F2_DECISION_NOT_AUTHENTIC")
        reviewer = rec.get("reviewer") or {}
        if reviewer.get("proof_id") != principal.proof_id or reviewer.get("subject") != principal.subject:
            return _closed("REVIEW_CONSUMER_MISMATCH")
        if rec.get("consumed"):
            return {"accepted": True, "reason": None, "gate": "OPEN_FOR_THIS_ATTEMPT",
                    "decision": rec, "f2": rec, "idempotent": True}
        updated = dict(rec)
        updated["consumed"] = True
        updated["consumed_at"] = common.now_iso()
        updated["decision_mac"] = receipts.local_mac({k: updated.get(k) for k in DECISION_FIELDS})
        path = _decision_path()
        rows = _read_decisions()
        rewritten = []
        replaced = False
        for row in rows:
            if (not replaced and row.get("decision_mac") == rec.get("decision_mac")
                    and row.get("mission_id") == mission_id and row.get("attempt") == attempt):
                rewritten.append(updated)
                replaced = True
            else:
                rewritten.append(row)
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rewritten), encoding="utf-8")
        tmp.replace(path)
        readback = readback_decision(mission_id, attempt, snapshot.get("task_id"), snapshot.get("claim_token_sha256"))
        if not readback or not readback.get("consumed"):
            return _closed("F2_READBACK_FAILED")
        return {"accepted": True, "reason": None, "gate": "OPEN_FOR_THIS_ATTEMPT",
                "decision": readback, "f2": readback, "idempotent": False}
