"""Authenticated independent-review bridge for the OAC-011 read-only perimeter.

The server derives the current snapshot from catalog pins, donor bytes, candidate Git OID, persisted per-attempt
artifact/report/receipt and the live TaskQueue claim. A caller snapshot is never authority. Local HMAC is integrity,
not reviewer authenticity. F2 historical readback is diagnostic and does not authorize an effect.
"""
import hashlib
import json
import math
import os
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


def _authority_lock_path():
    return common.state_dir() / "oac011_authority.lock"


def _authority_lock():
    return IdentityLock(_authority_lock_path(), timeout=10.0, label="oac011-authority")


def mobile_stop_control(enabled, session_valid):
    """Immediate cooperative STOP request, then acknowledge at the existing OAC commit lock.
    Only called by the authenticated mobile handler. Resume never clears the request outside the lock.
    A raw flag is not an acknowledged fence; work already ordered before it may finish.
    """
    flag = common.state_dir() / "STOP"
    try:
        if not session_valid():
            return 401, {"ok": False, "acknowledged": False, "error": "AUTH_REQUIRED"}
        if enabled:
            flag.write_text(common.now_iso(), encoding="utf-8")
        with _authority_lock():
            if not session_valid():
                return 401, {"ok": False, "acknowledged": False, "error": "AUTH_REQUIRED",
                             "stop_requested": common.stop_requested()}
            if enabled:
                flag.write_text(common.now_iso(), encoding="utf-8")
            else:
                flag.unlink(missing_ok=True)
            return 200, {"ok": True, "acknowledged": True, "stop_requested": enabled,
                         "scope": "OAC011_COMMIT_ORDER",
                         "note": ("STOP confermato; un passo gia ordinato prima della conferma puo essere terminato."
                                  if enabled else "Ripresa confermata; nessuna missione avviata.")}
    except TimeoutError:
        return 503, {"ok": False, "acknowledged": False, "stop_requested": common.stop_requested(),
                     "error": "STOP_CONTROL_LOCK_TIMEOUT"}
    except OSError:
        return 503, {"ok": False, "acknowledged": False, "stop_requested": common.stop_requested(),
                     "error": "STOP_CONTROL_IO_FAILED"}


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


def _admission_path():
    return common.state_dir() / "oac011_owner_admission.json"


def _claim_binding_path():
    return common.state_dir() / "oac011_owner_claim_binding.json"


GRANT_IDENTITY = ("kind", "grant_id", "mission_id", "task_id", "tenant_id", "owner_subject", "owner_proof_id",
                  "admitted_at", "expires_at", "revoked", "contract_sha256", "source_file_sha256", "code_sha256",
                  "donor_path", "git_oid")
ADMISSION_TTL_S = 3600.0
ADMISSION_TTL_MAX_S = 3600.0


def _intent_path(attempt):
    return common.state_dir() / "readonly_completions" / OAC011 / ("%s.intent.json" % attempt)


def _contract_sha(prepared):
    return hashlib.sha256(json.dumps(prepared, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def catalog_pins():
    """Catalog and candidate pins only. Does not open the donor file."""
    prepared = prepared_oac011()
    source = prepared.get("source") or {}
    donor = Path(source.get("path") or "")
    try:
        resolved = donor.resolve()
    except OSError:
        raise ReviewRefused("AUTHORIZED_SOURCE_MISSING")
    if resolved != DONOR_ALLOWED.resolve():
        raise ReviewRefused("SOURCE_OUT_OF_SCOPE")
    if not source.get("source_file_sha256") or not source.get("code_sha256"):
        raise ReviewRefused("SOURCE_PIN_MISSING")
    return prepared, {
        "contract_sha256": _contract_sha(prepared),
        "source_file_sha256": source.get("source_file_sha256"),
        "code_sha256": source.get("code_sha256"),
        "donor_path": str(DONOR_ALLOWED),
        "git_oid": candidate_git_oid(),
    }


def _grant_mac(rec):
    return receipts.local_mac({k: rec.get(k) for k in GRANT_IDENTITY})


def _admission_authentic(rec):
    if not isinstance(rec, dict) or rec.get("kind") != "OWNER_READONLY_ADMISSION" or not rec.get("grant_id"):
        return False
    try:
        receipts.verify_local_mac({k: rec.get(k) for k in GRANT_IDENTITY}, rec.get("grant_mac") or rec.get("mac"))
    except receipts.ReceiptRejected:
        return False
    return True


def _binding_authentic(rec, grant_id):
    if not isinstance(rec, dict) or rec.get("grant_id") != grant_id:
        return False
    body = {k: rec.get(k) for k in rec if k != "mac"}
    try:
        receipts.verify_local_mac(body, rec.get("mac"))
    except receipts.ReceiptRejected:
        return False
    return True


def _finite_positive(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if isinstance(value, bool) or not math.isfinite(number) or number <= 0:
        return None
    return number


def _admission_ttl():
    raw = os.environ.get("NEXUS_OAC011_ADMISSION_TTL_S")
    ttl = ADMISSION_TTL_S if raw in (None, "") else _finite_positive(raw)
    if ttl is None or ttl > ADMISSION_TTL_MAX_S:
        raise ReviewRefused("OWNER_ADMISSION_TTL_INVALID")
    return ttl


def _claim_view(task=None):
    task = task or loop.queue().get(loop.task_id_for(OAC011))
    claim = task.get("dispatch_claim") or {}
    logical = claim.get("token")
    fence = claim.get("executor_fence") or logical
    return task, claim, logical, fence


def _logical_digest(logical):
    return receipts.digest(logical.encode("utf-8")) if isinstance(logical, str) and logical else None


def admit_owner_readonly(principal):
    """Explicit owner admission bound to mission, contract, donor pins and candidate OID. Does not change catalog status."""
    from jarvis_v1.principal_admission import AdmittedPrincipal, AdmissionDenied, OWNER, PROOF_SESSION
    if common.stop_requested():
        raise ReviewRefused("STOP_PRESENT")
    if not isinstance(principal, AdmittedPrincipal):
        raise ReviewRefused("OWNER_NOT_ADMITTED")
    try:
        principal.check(full=True)
    except AdmissionDenied as e:
        raise ReviewRefused(e.reason)
    if principal.proof_kind != PROOF_SESSION or principal.policy_class != OWNER:
        raise ReviewRefused("OWNER_SESSION_REQUIRED")
    prepared, pins = catalog_pins()
    if prepared.get("admission_status") != "PREPARED_NOT_ADMITTED" or prepared.get("execution_authorized"):
        raise ReviewRefused("OAC011_ADMISSION_STATE_INVALID")
    now = time.time()
    rec = {
        "kind": "OWNER_READONLY_ADMISSION", "mission_id": OAC011, "task_id": loop.task_id_for(OAC011),
        "tenant_id": principal.tenant_id, "owner_subject": principal.subject, "owner_proof_id": principal.proof_id,
        "admitted_at": common.now_iso(), "expires_at": now + _admission_ttl(), "revoked": False, **pins,
    }
    rec["grant_id"] = receipts.digest({k: rec[k] for k in GRANT_IDENTITY if k not in ("grant_id", "revoked")})
    rec["grant_mac"] = _grant_mac(rec)
    rec["mac"] = rec["grant_mac"]
    with _authority_lock():
        if common.stop_requested():
            raise ReviewRefused("STOP_PRESENT")
        common.atomic_write_json(_admission_path(), rec)
    return rec


def revoke_owner_readonly(principal):
    """Owner session revokes the current grant. Catalog status stays PREPARED_NOT_ADMITTED."""
    from jarvis_v1.principal_admission import AdmittedPrincipal, AdmissionDenied, OWNER, PROOF_SESSION
    if not isinstance(principal, AdmittedPrincipal):
        raise ReviewRefused("OWNER_NOT_ADMITTED")
    try:
        principal.check(full=True)
    except AdmissionDenied as e:
        raise ReviewRefused(e.reason)
    if principal.proof_kind != PROOF_SESSION or principal.policy_class != OWNER:
        raise ReviewRefused("OWNER_SESSION_REQUIRED")
    with _authority_lock():
        rec = common.read_json(_admission_path(), None)
        if not _admission_authentic(rec):
            raise ReviewRefused("OWNER_ADMISSION_REQUIRED")
        rec = dict(rec)
        rec["revoked"] = True
        rec["revoked_at"] = common.now_iso()
        rec["grant_mac"] = _grant_mac(rec)
        rec["mac"] = rec["grant_mac"]
        common.atomic_write_json(_admission_path(), rec)
        return rec


def require_owner_admission(*, claim_token=None, attempt=None, bind_claim=False):
    rec = common.read_json(_admission_path(), None)
    if not _admission_authentic(rec):
        raise ReviewRefused("OWNER_ADMISSION_REQUIRED")
    if rec.get("revoked") is not False:
        raise ReviewRefused("OWNER_ADMISSION_REVOKED")
    expires_at = _finite_positive(rec.get("expires_at"))
    if expires_at is None:
        raise ReviewRefused("OWNER_ADMISSION_TTL_INVALID")
    if time.time() >= expires_at:
        raise ReviewRefused("OWNER_ADMISSION_EXPIRED")
    prepared, pins = catalog_pins()
    if prepared.get("admission_status") != "PREPARED_NOT_ADMITTED" or prepared.get("execution_authorized"):
        raise ReviewRefused("OAC011_ADMISSION_STATE_INVALID")
    if rec.get("mission_id") != OAC011 or rec.get("task_id") != loop.task_id_for(OAC011) or rec.get("tenant_id") != _tenant_id():
        raise ReviewRefused("OWNER_ADMISSION_SCOPE_MISMATCH")
    if rec.get("contract_sha256") != pins.get("contract_sha256"):
        raise ReviewRefused("CURRENT_CONTRACT_MISMATCH")
    for key in ("source_file_sha256", "code_sha256", "git_oid", "donor_path"):
        if rec.get(key) != pins.get(key):
            raise ReviewRefused("OWNER_ADMISSION_PIN_MISMATCH")
    binding = common.read_json(_claim_binding_path(), None)
    out = dict(rec)
    if _binding_authentic(binding, rec.get("grant_id")):
        out["claim_token_sha256"] = binding.get("claim_token_sha256")
        out["attempt"] = binding.get("attempt")
    else:
        out["claim_token_sha256"] = None
        out["attempt"] = None
    if claim_token is not None:
        if type(attempt) is not int or isinstance(attempt, bool) or attempt < 1:
            raise ReviewRefused("REVIEW_TARGET_INVALID")
        _, _, digest = _require_live_claim(loop.task_id_for(OAC011), attempt, claimed_token=claim_token)
        bound_claim, bound_attempt = out.get("claim_token_sha256"), out.get("attempt")
        if bind_claim and bound_claim in (None, "") and bound_attempt in (None, ""):
            binding = {"grant_id": rec["grant_id"], "claim_token_sha256": digest, "attempt": attempt,
                       "task_id": loop.task_id_for(OAC011), "bound_at": common.now_iso()}
            binding["mac"] = receipts.local_mac({k: binding[k] for k in binding if k != "mac"})
            common.atomic_write_json(_claim_binding_path(), binding)
            out["claim_token_sha256"] = digest
            out["attempt"] = attempt
        elif bound_claim != digest or bound_attempt != attempt:
            raise ReviewRefused("OWNER_ADMISSION_CLAIM_MISMATCH")
    return out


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
        _, _, logical, fence = _claim_view(task)
        if not isinstance(logical, str) or not logical or not isinstance(fence, str) or not fence:
            raise ReviewRefused("LIVE_CLAIM_REQUIRED")
        if claimed_token is not None and claimed_token != fence:
            raise ReviewRefused("CLAIM_MISMATCH")
        record, _ = pa._verify_claim(q, task_id, logical, pa._owner_scope(), time.time())
        if int(record.get("dispatch_attempts") or 0) != attempt:
            raise ReviewRefused("CLAIM_ATTEMPT_MISMATCH")
        if (record.get("manifest") or {}).get("tenant_id") != _tenant_id():
            raise ReviewRefused("TENANT_MISMATCH")
        digest = _logical_digest(logical)
        if expected_digest is not None and digest != expected_digest:
            raise ReviewRefused("CLAIM_MISMATCH")
        if claimed_token is None and expected_digest is None:
            raise ReviewRefused("CLAIM_DIGEST_REQUIRED")
        return record, fence, digest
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
    """Persist donor evidence for one claimed attempt. Donor I/O requires a live claim."""
    _validate_target(OAC011, attempt)
    if common.stop_requested():
        raise ReviewRefused("STOP_PRESENT")
    require_owner_admission()
    if not isinstance(claim_token, str) or not claim_token:
        raise ReviewRefused("LIVE_CLAIM_REQUIRED")
    admission = require_owner_admission(claim_token=claim_token, attempt=attempt, bind_claim=True)
    prepared = prepared_oac011()
    if prepared.get("execution_authorized") or prepared.get("admission_status") != "PREPARED_NOT_ADMITTED":
        raise ReviewRefused("OAC011_ADMISSION_STATE_INVALID")
    task_id = loop.task_id_for(OAC011)
    tenant_id = _tenant_id()
    _, token, claim_sha = _require_live_claim(task_id, attempt, claimed_token=claim_token)
    binding_kind = "LIVE_QUEUE"
    source_sha, code_sha = _read_donor(prepared)
    if source_sha != admission.get("source_file_sha256") or code_sha != admission.get("code_sha256"):
        raise ReviewRefused("OWNER_ADMISSION_PIN_MISMATCH")
    git_oid = admission.get("git_oid")
    contract_sha = admission.get("contract_sha256")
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
        admission = require_owner_admission()
        binding = common.read_json(_claim_binding_path(), None)
        if (not _binding_authentic(binding, admission.get("grant_id"))
                or binding.get("claim_token_sha256") != stored.get("claim_token_sha256")
                or binding.get("attempt") != attempt):
            raise ReviewRefused("OWNER_ADMISSION_CLAIM_MISMATCH")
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


def admit_reviewer(*, session_token=None, decode=None, delegation_secret=None, store=None, kinds=None,
                  historical_completed=False):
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
            principal = sd.admit_from_delegation(store, delegation_secret, queue=loop.queue(), kinds=kinds,
                                                 historical_completed=historical_completed)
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


def _delegation_store(store=None):
    from jarvis_v1 import service_delegation as sd
    if store is not None:
        return store
    env = os.environ.get(sd.STORE_ENV)
    return sd.DelegationStore(env or (common.state_dir() / "delegations.json"))


def admit_f2_reader(*, session_token=None, decode=None, delegation_secret=None, store=None):
    """Admit an F2 reader: owner session or a scoped reviewer. Generic users are refused."""
    from jarvis_v1.principal_admission import admit_from_session, AdmissionDenied, OWNER, PROOF_SESSION
    if delegation_secret or (session_token and decode):
        try:
            if session_token:
                principal = admit_from_session(session_token, decode, kinds=(REVIEW_SCOPE,))
                if principal.proof_kind == PROOF_SESSION and principal.policy_class == OWNER:
                    return principal
            try:
                return admit_reviewer(session_token=session_token, decode=decode, delegation_secret=delegation_secret,
                                      store=store)
            except ReviewRefused as exc:
                if exc.reason != "TASK_NOT_ACTIVE" or not delegation_secret:
                    raise
                return admit_reviewer(delegation_secret=delegation_secret, store=store, historical_completed=True)
        except AdmissionDenied as e:
            raise ReviewRefused(e.reason)
    raise ReviewRefused("F2_READER_NOT_ADMITTED")


def authorize_f2_reader(principal, mission_id, attempt):
    _validate_target(mission_id, attempt)
    from jarvis_v1.principal_admission import AdmittedPrincipal, AdmissionDenied, OWNER, PROOF_SESSION
    if not isinstance(principal, AdmittedPrincipal):
        raise ReviewRefused("F2_READER_NOT_ADMITTED")
    try:
        principal.check(full=True)
    except AdmissionDenied as e:
        raise ReviewRefused(e.reason)
    if principal.tenant_id != _tenant_id():
        raise ReviewRefused("TENANT_MISMATCH")
    if principal.proof_kind == PROOF_SESSION and principal.policy_class == OWNER:
        return principal
    snapshot = None
    try:
        snapshot = common.read_json(_attempt_path(mission_id, attempt), None)
    except Exception:
        snapshot = None
    denied = _reviewer_allowed(principal, snapshot if isinstance(snapshot, dict) else {"task_id": loop.task_id_for(OAC011), "tenant_id": _tenant_id()})
    if denied:
        raise ReviewRefused(denied.get("reason") or "F2_READER_NOT_AUTHORIZED")
    if principal.task_id and principal.task_id != loop.task_id_for(OAC011):
        raise ReviewRefused("REVIEW_TASK_MISMATCH")
    if principal.delegation_id:
        rec = (_delegation_store().load() or {}).get(principal.delegation_id)
        if not isinstance(rec, dict) or rec.get("attempt") != attempt or rec.get("task_id") != loop.task_id_for(OAC011):
            raise ReviewRefused("F2_READER_NOT_AUTHORIZED")
        if rec.get("tenant_id") != _tenant_id() or rec.get("revoked") is not False:
            raise ReviewRefused("F2_READER_NOT_AUTHORIZED")
    return principal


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
    if principal.proof_kind != "SERVICE_DELEGATION" or reviewer.get("proof_kind") != "SERVICE_DELEGATION":
        return _closed("FIRST_MISSION_DELEGATION_REQUIRED")
    try:
        _reviewer_still_valid(rec, snapshot)
    except ReviewRefused as e:
        return _closed(e.reason)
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
        task = loop.queue().get(loop.task_id_for(OAC011))
        if task.get("state") == "COMPLETED":
            snapshot = server_snapshot(mission_id, attempt, require_live_claim=False)
            rec = readback_decision(mission_id, attempt, snapshot.get("task_id"), snapshot.get("claim_token_sha256"))
            reviewer = (rec or {}).get("reviewer") or {}
            if rec and rec.get("consumed") and reviewer.get("proof_id") == principal.proof_id:
                _reviewer_still_valid(rec)
                digest = snapshot.get("claim_token_sha256")
                done = common.read_json(_complete_path(attempt), None)
                if _completion_authentic(done, attempt, digest) and done.get("decision_id") == rec.get("decision_id"):
                    return {"accepted": True, "reason": None, "gate": "CLOSED", "execution_authorized": False,
                            "decision": rec, "f2": rec, "idempotent": True, "state": "REVIEW_CONSUMED_FOR_THIS_ATTEMPT",
                            "completion": {"accepted": True, "idempotent": True, "outcome": "COMPLETED_READ_ONLY",
                                           "attempt": attempt, "gate": "CLOSED", "execution_authorized": False,
                                           "completion": done}}
                _, _, _, fence = _claim_view(task)
                recovered = reconcile_readonly_completion(fence, principal=principal) if fence else _closed("LIVE_CLAIM_REQUIRED")
                if recovered.get("outcome") == "COMPLETED_READ_ONLY" and _completion_authentic(
                        recovered.get("completion"), attempt, digest):
                    return {"accepted": True, "reason": None, "gate": "CLOSED", "execution_authorized": False,
                            "decision": rec, "f2": rec, "idempotent": True, "state": "REVIEW_CONSUMED_FOR_THIS_ATTEMPT",
                            "completion": recovered}
                return _closed(recovered.get("reason") or "COMPLETION_INCOMPLETE")
            return _closed("TASK_NOT_ACTIVE")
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
            consumed_now = {"accepted": True, "reason": None, "gate": "CLOSED", "execution_authorized": False,
                            "decision": rec, "f2": rec, "idempotent": True, "state": "REVIEW_CONSUMED_FOR_THIS_ATTEMPT"}
        else:
            event = {"decision_id": rec["decision_id"], "mission_id": mission_id, "attempt": attempt,
                     "task_id": snapshot["task_id"], "claim_token_sha256": snapshot["claim_token_sha256"],
                     "consumer": principal.describe(), "at": common.now_iso()}
            event["consume_mac"] = receipts.local_mac(event)
            common.append_jsonl(_consume_path(), event)
            readback = readback_decision(mission_id, attempt, snapshot.get("task_id"), snapshot.get("claim_token_sha256"))
            if not readback or not readback.get("consumed"):
                return _closed("F2_READBACK_FAILED")
            consumed_now = {"accepted": True, "reason": None, "gate": "CLOSED", "execution_authorized": False,
                            "decision": readback, "f2": readback, "idempotent": False,
                            "state": "REVIEW_CONSUMED_FOR_THIS_ATTEMPT"}
    _, _, _, fence = _claim_view()
    consumed_now["completion"] = continue_readonly(principal, fence) if fence else _closed("LIVE_CLAIM_REQUIRED")
    return consumed_now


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
    return (rec.get("git_write") is False and rec.get("knowledge_promotion") is False
            and rec.get("decision_id") not in (None, ""))


def _reviewer_still_valid(decision, snapshot=None):
    if common.stop_requested():
        raise ReviewRefused("STOP_PRESENT")
    reviewer = (decision or {}).get("reviewer") or {}
    snapshot = snapshot or {}
    if reviewer.get("tenant_id") != _tenant_id():
        raise ReviewRefused("TENANT_MISMATCH")
    if reviewer.get("proof_kind") == "SERVICE_DELEGATION":
        from jarvis_v1 import service_delegation as sd
        from jarvis_v1 import principal_admission as pa
        store_path = common.state_dir() / "delegations.json"
        env = os.environ.get(sd.STORE_ENV)
        store = sd.DelegationStore(env or store_path)
        rec = (store.load() or {}).get(reviewer.get("delegation_id"))
        if not isinstance(rec, dict) or rec.get("revoked") is not False:
            raise ReviewRefused("DELEGATION_REVOKED")
        expires_at = _finite_positive(rec.get("expires_at"))
        if expires_at is None:
            raise ReviewRefused("DELEGATION_EXPIRY_UNREADABLE")
        if time.time() >= expires_at:
            raise ReviewRefused("DELEGATION_EXPIRED")
        if rec.get("task_id") != loop.task_id_for(OAC011) or rec.get("tenant_id") != _tenant_id():
            raise ReviewRefused("OWNER_ADMISSION_SCOPE_MISMATCH")
        if REVIEW_SCOPE not in (rec.get("kinds") or ()):
            raise ReviewRefused("REVIEW_SCOPE_NOT_GRANTED")
        if rec.get("service_id") not in REVIEW_SERVICE_IDS:
            raise ReviewRefused("REVIEWER_ROLE_NOT_AUTHORIZED")
        task, _, logical, fence = _claim_view()
        if not isinstance(logical, str) or not logical or not isinstance(fence, str) or not fence:
            raise ReviewRefused("LIVE_CLAIM_REQUIRED")
        if rec.get("claim_fp") != pa._fingerprint(logical):
            raise ReviewRefused("CLAIM_NO_LONGER_HELD")
        if int(task.get("dispatch_attempts") or 0) != rec.get("attempt"):
            raise ReviewRefused("ATTEMPT_CHANGED")
        if snapshot.get("attempt") not in (None, rec.get("attempt")):
            raise ReviewRefused("CLAIM_ATTEMPT_MISMATCH")
        if snapshot.get("claim_token_sha256") and snapshot.get("claim_token_sha256") != _logical_digest(logical):
            raise ReviewRefused("CLAIM_MISMATCH")
        return True
    if reviewer.get("proof_kind") == "SESSION":
        valid_until = _finite_positive(reviewer.get("valid_until"))
        if valid_until is None or time.time() >= valid_until:
            raise ReviewRefused("SESSION_EXPIRED")
        if REVIEW_SCOPE not in (reviewer.get("requested_kinds") or ()):
            raise ReviewRefused("REVIEW_SCOPE_NOT_GRANTED")
        subject = str(reviewer.get("subject") or "")
        subject_id = subject.split(":", 1)[-1] if subject.startswith("jarvis:") else subject
        allowed = False
        for entry in _allowlist():
            if isinstance(entry, dict) and entry.get("subject_id") == subject_id:
                allowed = (entry.get("task_id") == loop.task_id_for(OAC011) and entry.get("tenant_id") == _tenant_id()
                           and entry.get("scope") == REVIEW_SCOPE)
                break
        if not allowed:
            raise ReviewRefused("REVIEWER_ROLE_NOT_AUTHORIZED")
        raise ReviewRefused("FIRST_MISSION_DELEGATION_REQUIRED")
    raise ReviewRefused("REVIEWER_NOT_ADMITTED")


def _consumed_authority(attempt, principal=None):
    if common.stop_requested():
        raise ReviewRefused("STOP_PRESENT")
    require_owner_admission()
    snapshot = server_snapshot(OAC011, attempt, require_live_claim=True)
    rec = readback_decision(OAC011, attempt, snapshot.get("task_id"), snapshot.get("claim_token_sha256"))
    if not decision_authentic(rec, snapshot) or not rec.get("consumed"):
        raise ReviewRefused("REVIEW_NOT_CONSUMED")
    if principal is not None:
        auth = current_authorization(principal, OAC011, attempt)
        if not auth.get("execution_authorized"):
            raise ReviewRefused(auth.get("reason") or "REVIEW_NOT_CONSUMED")
    else:
        _reviewer_still_valid(rec, snapshot)
    return snapshot, rec


def _intent_authentic(rec, attempt, digest):
    if not isinstance(rec, dict) or rec.get("state") != "COMPLETION_INTENT":
        return False
    if rec.get("attempt") != attempt or rec.get("claim_token_sha256") != digest or rec.get("mission_id") != OAC011:
        return False
    body = {k: rec.get(k) for k in rec if k != "mac"}
    try:
        receipts.verify_local_mac(body, rec.get("mac"))
    except receipts.ReceiptRejected:
        return False
    return True


def _pause_before_commit():
    if os.environ.get("NEXUS_MIN_PAUSE_BEFORE_COMMIT") != "1":
        return
    marker = common.state_dir() / "pause_before_commit.ready"
    release = common.state_dir() / "pause_before_commit.go"
    marker.write_text("1", encoding="utf-8")
    deadline = time.time() + 30
    while time.time() < deadline and not release.exists():
        time.sleep(0.02)
    if not release.exists():
        raise ReviewRefused("COMMIT_PAUSE_TIMEOUT")


def _commit_readonly(attempt, principal, fence, digest):
    """Linearization point: authority lock, delegation-store lock, current recheck, then queue COMPLETED."""
    with _authority_lock():
        store = _delegation_store()
        with IdentityLock(store._lock_path, timeout=10.0, label="delegations"):
            if common.stop_requested():
                raise ReviewRefused("STOP_PRESENT")
            _require_live_claim(loop.task_id_for(OAC011), attempt, claimed_token=fence)
            snapshot, decision = _consumed_authority(attempt, principal)
            grant = require_owner_admission()
            if grant.get("claim_token_sha256") != digest or grant.get("attempt") != attempt:
                raise ReviewRefused("OWNER_ADMISSION_CLAIM_MISMATCH")
            _, claim, logical, current_fence = _claim_view()
            if current_fence != fence or _logical_digest(logical) != digest:
                raise ReviewRefused("CLAIM_MISMATCH")
            if common.stop_requested():
                raise ReviewRefused("STOP_PRESENT")
            _consumed_authority(attempt, principal)
            require_owner_admission()
            loop.queue().transition(
                loop.task_id_for(OAC011), "COMPLETED", _claim_token=logical, _expected_executor_fence=fence,
                minimum_result={
                    "outcome": "COMPLETED_READ_ONLY", "attempt": attempt,
                    "decision_id": decision["decision_id"], "claim_token_sha256": digest,
                    "grant_id": grant.get("grant_id"), "generation": claim.get("generation"),
                    "executor_fence_sha256": receipts.digest(fence.encode("utf-8")),
                    "committed_at": common.now_iso(),
                })
            return snapshot, decision


def complete_readonly(principal, claim_token):
    """Terminal read-only completion. The commit point rechecks STOP, grant, delegation, fence and consume."""
    if common.stop_requested():
        return _closed("STOP_PRESENT")
    try:
        task = loop.queue().get(loop.task_id_for(OAC011))
        attempt = int(task.get("dispatch_attempts") or 0)
        _, _, logical, _ = _claim_view(task)
        digest = _logical_digest(logical)
        existing = common.read_json(_complete_path(attempt), None)
        if task.get("state") == "COMPLETED":
            _, _, _, fence_now = _claim_view(task)
            if fence_now and claim_token != fence_now:
                return _closed("CLAIM_MISMATCH")
            if _completion_authentic(existing, attempt, digest):
                return {"accepted": True, "idempotent": True, "outcome": "COMPLETED_READ_ONLY", "attempt": attempt,
                        "execution_authorized": False, "gate": "CLOSED", "completion": existing}
            return _closed("COMPLETION_INCOMPLETE")
        _, fence, digest = _require_live_claim(loop.task_id_for(OAC011), attempt, claimed_token=claim_token)
        snapshot, decision = _consumed_authority(attempt, principal)
    except ReviewRefused as e:
        return _closed(e.reason)
    except Exception:
        return _closed("CLAIM_UNVERIFIABLE")
    try:
        _require_live_claim(loop.task_id_for(OAC011), attempt, claimed_token=fence)
        snapshot, decision = _consumed_authority(attempt, principal)
    except ReviewRefused as e:
        return _closed(e.reason)
    existing = common.read_json(_complete_path(attempt), None)
    if _completion_authentic(existing, attempt, digest):
        if loop.queue().get(loop.task_id_for(OAC011)).get("state") != "COMPLETED":
            try:
                _commit_readonly(attempt, principal, fence, digest)
            except ReviewRefused as e:
                return _closed(e.reason)
            except Exception:
                return _closed("QUEUE_COMPLETION_REFUSED")
        return {"accepted": True, "idempotent": True, "outcome": "COMPLETED_READ_ONLY", "attempt": attempt,
                "execution_authorized": False, "gate": "CLOSED", "completion": existing}
    intent = {"mission_id": OAC011, "attempt": attempt, "task_id": loop.task_id_for(OAC011),
              "claim_token_sha256": digest, "decision_id": decision["decision_id"],
              "state": "COMPLETION_INTENT", "git_write": False, "knowledge_promotion": False,
              "at": common.now_iso()}
    intent["mac"] = receipts.local_mac({k: intent[k] for k in intent if k != "mac"})
    common.atomic_write_json(_intent_path(attempt), intent)
    if os.environ.get("NEXUS_MIN_CRASH_AFTER") == "readonly_intent":
        return _closed("COMPLETION_INTERRUPTED")
    try:
        _pause_before_commit()
        _commit_readonly(attempt, principal, fence, digest)
    except ReviewRefused as e:
        return _closed(e.reason)
    except Exception:
        return _closed("QUEUE_COMPLETION_REFUSED")
    if os.environ.get("NEXUS_MIN_CRASH_AFTER") == "readonly_transition":
        return _closed("COMPLETION_INTERRUPTED")
    completion = dict(intent, state="COMPLETED_READ_ONLY")
    completion["mac"] = receipts.local_mac({k: completion[k] for k in completion if k != "mac"})
    common.atomic_write_json(_complete_path(attempt), completion)
    return {"accepted": True, "idempotent": False, "outcome": "COMPLETED_READ_ONLY", "attempt": attempt,
            "completion": completion, "execution_authorized": False, "gate": "CLOSED"}


def reconcile_readonly_completion(claim_token, principal=None):
    """Fail-closed recovery. A committed historical receipt is not a new permission and is not blocked by later STOP."""
    try:
        task = loop.queue().get(loop.task_id_for(OAC011))
        attempt = int(task.get("dispatch_attempts") or 0)
        _, _, logical, fence_now = _claim_view(task)
        digest = _logical_digest(logical)
        rec = common.read_json(_complete_path(attempt), None)
        intent = common.read_json(_intent_path(attempt), None)
        if task.get("state") == "COMPLETED":
            if fence_now and claim_token != fence_now:
                return _closed("CLAIM_MISMATCH")
            if _completion_authentic(rec, attempt, digest):
                return {"accepted": True, "idempotent": True, "outcome": "COMPLETED_READ_ONLY", "attempt": attempt,
                        "completion": rec, "gate": "CLOSED", "execution_authorized": False,
                        "historical_receipt": True, "current_authority": False}
            with _authority_lock(), IdentityLock(_delegation_store()._lock_path, timeout=10.0, label="delegations"):
                current, _, current_logical, current_fence = _claim_view()
                result = current.get("minimum_result") or {}
                if (current.get("state") != "COMPLETED" or current.get("action") != "minimum_readonly_oac011"
                        or current.get("dispatch_attempts") != attempt or not fence_now
                        or claim_token != current_fence or _logical_digest(current_logical) != digest
                        or result.get("outcome") != "COMPLETED_READ_ONLY"):
                    return _closed("CLAIM_MISMATCH")
                rec = common.read_json(_complete_path(attempt), None)
                intent = common.read_json(_intent_path(attempt), None)
                if _completion_authentic(rec, attempt, digest):
                    return {"accepted": True, "idempotent": True, "outcome": "COMPLETED_READ_ONLY", "attempt": attempt,
                            "completion": rec, "gate": "CLOSED", "execution_authorized": False,
                            "historical_receipt": True, "current_authority": False}
                if _complete_path(attempt).exists():
                    return _closed("COMPLETION_NOT_AUTHENTIC")
                snapshot = server_snapshot(OAC011, attempt, require_live_claim=False)
                decision = readback_decision(OAC011, attempt, snapshot.get("task_id"), snapshot.get("claim_token_sha256"))
                if (not _intent_authentic(intent, attempt, digest) or not decision_authentic(decision, snapshot)
                        or not decision.get("consumed") or intent.get("decision_id") != decision.get("decision_id")
                        or result.get("decision_id") != decision.get("decision_id")
                        or result.get("claim_token_sha256") != digest or result.get("attempt") != attempt):
                    return _closed("COMMIT_EVIDENCE_MISSING")
                completion = dict(intent, state="COMPLETED_READ_ONLY", historical=True, execution_authorized=False,
                                  grant_id=result.get("grant_id"), generation=result.get("generation"))
                completion["mac"] = receipts.local_mac({k: completion[k] for k in completion if k != "mac"})
                common.atomic_write_json(_complete_path(attempt), completion)
                return {"accepted": True, "idempotent": True, "outcome": "COMPLETED_READ_ONLY", "attempt": attempt,
                        "completion": completion, "gate": "CLOSED", "execution_authorized": False,
                        "historical_receipt": True, "current_authority": False}
        if claim_token != fence_now:
            raise ReviewRefused("CLAIM_MISMATCH")
        if common.stop_requested():
            raise ReviewRefused("STOP_PRESENT")
        _, fence, digest = _require_live_claim(loop.task_id_for(OAC011), attempt, claimed_token=claim_token)
    except ReviewRefused as e:
        return _closed(e.reason)
    except Exception:
        return _closed("CLAIM_UNVERIFIABLE")
    try:
        _require_live_claim(loop.task_id_for(OAC011), attempt, claimed_token=fence)
        _, decision = _consumed_authority(attempt, principal)
    except ReviewRefused as e:
        return _closed(e.reason)
    rec = common.read_json(_complete_path(attempt), None)
    intent = common.read_json(_intent_path(attempt), None)
    if _completion_authentic(rec, attempt, digest):
        try:
            _commit_readonly(attempt, principal, fence, digest)
        except ReviewRefused as e:
            return _closed(e.reason)
        except Exception:
            return _closed("QUEUE_COMPLETION_REFUSED")
        return {"accepted": True, "idempotent": True, "outcome": "COMPLETED_READ_ONLY", "attempt": attempt,
                "completion": rec, "gate": "CLOSED", "execution_authorized": False}
    if not _intent_authentic(intent, attempt, digest) or intent.get("decision_id") != decision.get("decision_id"):
        return _closed("COMPLETION_ABSENT" if not intent else "COMPLETION_NOT_AUTHENTIC")
    try:
        _pause_before_commit()
        _commit_readonly(attempt, principal, fence, digest)
    except ReviewRefused as e:
        return _closed(e.reason)
    except Exception:
        return _closed("QUEUE_COMPLETION_REFUSED")
    completion = dict(intent, state="COMPLETED_READ_ONLY")
    completion["mac"] = receipts.local_mac({k: completion[k] for k in completion if k != "mac"})
    common.atomic_write_json(_complete_path(attempt), completion)
    return {"accepted": True, "idempotent": True, "outcome": "COMPLETED_READ_ONLY", "attempt": attempt,
            "completion": completion, "gate": "CLOSED", "execution_authorized": False}


def continue_readonly(principal, claim_token):
    """Coordinator continuation after consume. Completes or reconciles the same attempt."""
    try:
        task = loop.queue().get(loop.task_id_for(OAC011))
        attempt = int(task.get("dispatch_attempts") or 0)
    except Exception:
        return _closed("CLAIM_UNVERIFIABLE")
    intent = common.read_json(_intent_path(attempt), None)
    existing = common.read_json(_complete_path(attempt), None)
    if intent or existing or task.get("state") == "COMPLETED":
        return reconcile_readonly_completion(claim_token, principal=principal)
    return complete_readonly(principal, claim_token)


def resume_terminal_readonly_if_pending():
    """Only repair the existing OAC-011 terminal receipt; never acquire or execute a new task."""
    try:
        task = loop.queue().get(loop.task_id_for(OAC011))
    except KeyError:
        return None
    if task.get("state") != "COMPLETED" or task.get("action") != "minimum_readonly_oac011":
        return None
    attempt = task.get("dispatch_attempts")
    _, _, logical, fence = _claim_view(task)
    if type(attempt) is not int or attempt < 1 or not fence or not logical:
        return {"task_id": loop.task_id_for(OAC011), "outcome": "BLOCKED", "reason": "CLAIM_UNVERIFIABLE"}
    if _completion_authentic(common.read_json(_complete_path(attempt), None), attempt, _logical_digest(logical)):
        return None
    return run_readonly_coordinator(fence)


def present_readonly_result(attempt=None):
    """Jarvis readback of a committed read-only result. Historical receipt is not a new permission."""
    task = loop.queue().get(loop.task_id_for(OAC011))
    attempt = int(task.get("dispatch_attempts") or 0) if attempt is None else attempt
    _, _, logical, _ = _claim_view(task)
    digest = _logical_digest(logical)
    rec = common.read_json(_complete_path(attempt), None)
    authentic = _completion_authentic(rec, attempt, digest)
    f2 = f2_readback(OAC011, attempt)
    return {
        "mission_id": OAC011, "task_id": loop.task_id_for(OAC011), "attempt": attempt,
        "queue_state": task.get("state"), "minimum_result": task.get("minimum_result"),
        "historical_receipt": rec if authentic else None, "receipt_authentic": authentic,
        "f2": f2, "execution_authorized": False, "current_authority": False,
        "admission_status": prepared_oac011().get("admission_status"),
        "note": "Historical receipt is not a new operational permission.",
    }


def run_readonly_coordinator(claim_token):
    """Existing coordinator entry for OAC-011 read-only. Does not admit the mission or write Git/Knowledge."""
    try:
        task = loop.queue().get(loop.task_id_for(OAC011))
        attempt = int(task.get("dispatch_attempts") or 0)
        if task.get("state") == "COMPLETED":
            done = reconcile_readonly_completion(claim_token)
            if done.get("outcome") == "COMPLETED_READ_ONLY":
                return {"task_id": loop.task_id_for(OAC011), **done}
            return {"task_id": loop.task_id_for(OAC011), "outcome": "BLOCKED", "reason": done.get("reason")}
    except Exception:
        pass
    if common.stop_requested():
        return {"task_id": loop.task_id_for(OAC011), "outcome": "STOPPED", "reason": "STOP_PRESENT"}
    try:
        require_owner_admission()
        task = loop.queue().get(loop.task_id_for(OAC011))
        attempt = int(task.get("dispatch_attempts") or 0)
        if task.get("state") == "COMPLETED":
            _, _, logical, _ = _claim_view(task)
            digest = _logical_digest(logical)
            rec = common.read_json(_complete_path(attempt), None)
            _, _, _, fence_now = _claim_view(task)
            if fence_now and claim_token != fence_now:
                return {"task_id": loop.task_id_for(OAC011), "outcome": "BLOCKED", "reason": "CLAIM_MISMATCH"}
            if _completion_authentic(rec, attempt, digest):
                return {"task_id": loop.task_id_for(OAC011), "outcome": "COMPLETED_READ_ONLY", "attempt": attempt,
                        "completion": rec, "execution_authorized": False}
            done = reconcile_readonly_completion(claim_token)
            if done.get("outcome") == "COMPLETED_READ_ONLY":
                return {"task_id": loop.task_id_for(OAC011), **done}
            return {"task_id": loop.task_id_for(OAC011), "outcome": "BLOCKED", "reason": done.get("reason")}
        _require_live_claim(loop.task_id_for(OAC011), attempt, claimed_token=claim_token)
        prepared = prepare_readonly_attempt(attempt, claim_token=claim_token)
    except ReviewRefused as e:
        return {"task_id": loop.task_id_for(OAC011), "outcome": "BLOCKED", "reason": e.reason}
    f2 = f2_readback(OAC011, attempt)
    if not f2.get("review_consumed"):
        return {"task_id": loop.task_id_for(OAC011), "outcome": "AWAITING_AUTHENTICATED_REVIEW",
                "attempt": attempt, "snapshot": prepared["snapshot"], "f2": f2, "execution_authorized": False}
    done = continue_readonly(None, claim_token)
    if done.get("outcome") == "COMPLETED_READ_ONLY":
        return {"task_id": loop.task_id_for(OAC011), "outcome": "COMPLETED_READ_ONLY", "attempt": attempt,
                "completion": done.get("completion"), "f2": f2, "execution_authorized": False}
    return {"task_id": loop.task_id_for(OAC011), "outcome": "BLOCKED", "reason": done.get("reason"),
            "attempt": attempt, "f2": f2, "execution_authorized": False}
