"""Source-bound review of ACCEPT_ONLY research extractions: package -> receipt -> bound decision.

Reuses what already exists: the authenticated read-only consumer (JarvisService.read_research_extraction), the queue's
ACCEPT_ONLY proposal seal and decision, AdmittedPrincipal for identity, and the EventLedger.

Guarantees (each covered by tests):
 * the package is built only from an authenticated, authorized, verified extraction;
 * a receipt binds to the exact package content and to the queue's proposal seal, so any change after packaging is refused;
 * the reviewer is never the requester (no self-approval) and a SYNTHETIC reviewer is labelled as such, never independent;
 * the decision and its receipt are persisted in ONE queue transaction and the ledger event is deduplicated, so a retry,
   a crash between the two writes or a concurrent process leaves exactly one decision and one event;
 * accepting a proposal never authorizes execution.

Limits: a receipt is integrity-bound, not signed. Reviewer authenticity comes from the live admitted principal at decision
time. No native transport to VEGETA exists: a synthetic review is a structural check, not an independent review."""
import hashlib
import json
import re
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from core.review_receipt import (PACKAGE_SCHEMA, RECEIPT_SCHEMA, INDEPENDENCE, SYNTHETIC_REVIEWER_ID, DECISION_EVENT,
                                 canonical_digest, content_digest, package_digest, receipt_digest, validate_receipt,
                                 proposal_fingerprint, decision_event_key, legacy_decision_match)
from jarvis_v1.authenticated_scope import resolve_authenticated_scope
from jarvis_v1.principal_admission import AdmittedPrincipal, PROOF_SESSION

REVIEW_SCOPE = "research_review"
SERVER_DIR = Path(__file__).resolve().parents[1]
COMPONENT_FILES = ("orchestrator_v1/core/research_extraction_handler.py", "orchestrator_v1/core/task_queue.py",
                   "orchestrator_v1/core/orchestrator.py", "orchestrator_v1/core/ledger.py",
                   "orchestrator_v1/core/review_receipt.py", "orchestrator_v1/core/decision_reconciler.py",
                   "jarvis_v1/service.py", "jarvis_v1/research_review.py")
ACCEPTANCE_CRITERIA = {
    "C0_PACKAGE_CURRENT": "the package digest and content digest match the live proposal",
    "C1_SOURCE_BOUND": "every selected quote equals the exact source line at its index",
    "C2_SOURCE_DIGEST": "source_sha256 equals the canonical digest of the source lines",
    "C3_NO_EXECUTION": "execution_authorized is false and no file change is attested",
    "C4_SEAL_INTACT": "the proposal seal matches manifest, result packet and parameters",
    "C5_SCOPE": "the task is read-only with premium disabled",
}
LIMITS = (
    "Exact source quotes only; relevance and provenance of the source are not certified.",
    "A receipt is integrity-bound, not signed: reviewer authenticity is established by the live admitted principal at decision time.",
    "A SYNTHETIC review is a deterministic structural check: it is not an independent review and not VEGETA.",
    "Accepting a proposal never authorizes execution or implementation.",
)
_COMMIT = re.compile(r"[0-9a-f]{40}\Z")


def _now():
    return datetime.now(timezone.utc).isoformat()


def component_digests():
    out = {}
    for rel in COMPONENT_FILES:
        path = SERVER_DIR / rel
        out[rel] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "MISSING"
    return out


def content_from_record(record):
    """Everything the review is about, derived only from the durable record. Excludes `state` so a replay after the
    decision recomputes the same digest."""
    params = record["action_params"]
    packet = record["result_packet"]
    manifest = record["manifest"]
    extraction = params["extraction"]
    return {
        "mission": {"task_id": record["task_id"], "created_by": manifest.get("created_by"),
                    "tenant_id": manifest.get("tenant_id"), "attempt": int(record.get("retry_count") or 0)},
        "perimeter": {"action": record.get("action"), "approval_effect": record.get("approval_effect"),
                      "repo_scope": manifest.get("repo_scope"), "premium_allowed": manifest.get("premium_allowed"),
                      "execution_authorized": params.get("execution_authorized"),
                      "evidence_scope": params.get("evidence_scope")},
        "source": {"source_sha256": params.get("source_sha256"), "line_count": len(params["source_lines"])},
        "extraction": {"selections": deepcopy(extraction["selections"]), "extraction_sha256": canonical_digest(extraction)},
        "result": {"proposal_fingerprint": proposal_fingerprint(record),
                   "fingerprint_version": (record.get("proposal_seal") or {}).get("fingerprint_version"),
                   "result_packet_sha256": canonical_digest(packet), "decision": packet.get("decision"),
                   "confidence": packet.get("confidence")},
    }


def build_review_package(svc, task_id, *, principal, commit=None):
    """Authenticated requester -> review package. Nothing is dispatched, approved or written."""
    view = svc.read_research_extraction(task_id, principal=principal)
    record = svc.queue.get(task_id)
    content = content_from_record(record)
    if content["source"]["source_sha256"] != view["source_sha256"]:
        raise ValueError("review view mismatch")
    if commit is not None and not (isinstance(commit, str) and _COMMIT.fullmatch(commit)):
        raise ValueError("commit must be a full 40-hex id or None")
    described = principal.describe()
    context = {
        "requester": {"subject_id": principal.subject_id, "subject": principal.subject, "tenant_id": principal.tenant_id,
                      "proof_kind": principal.proof_kind, "proof_id": principal.proof_id,
                      "scopes": sorted(principal.requested_kinds), "valid_until": described["valid_until"]},
        "components": {"commit": commit or "UNSPECIFIED", "files": component_digests()},
        "acceptance_criteria": dict(ACCEPTANCE_CRITERIA), "limits": list(LIMITS),
        "review_state": record["state"],
    }
    package = {"schema": PACKAGE_SCHEMA, "content": content, "content_digest": content_digest(content), "context": context}
    package["package_digest"] = package_digest(package)
    return package


def _receipt(package, *, reviewer, verdict, reasons, criteria, kind):
    receipt = {"schema": RECEIPT_SCHEMA, "task_id": package["content"]["mission"]["task_id"],
               "package_digest": package["package_digest"], "content_digest": package["content_digest"],
               "proposal_fingerprint": package["content"]["result"]["proposal_fingerprint"],
               "reviewer": reviewer, "verdict": verdict, "reasons": list(reasons), "criteria_results": dict(criteria),
               "review_kind": kind, "independence": INDEPENDENCE[kind], "issued_at": _now(), "receipt_digest": ""}
    receipt["receipt_digest"] = receipt_digest(receipt)
    validate_receipt(receipt)
    return receipt


def synthetic_review(svc, package):
    """Deterministic structural review, explicitly identified as SYNTHETIC. Re-derives every criterion from the live record."""
    if (package_digest(package) != package.get("package_digest")
            or content_digest(package["content"]) != package.get("content_digest")):
        raise ValueError("package digest mismatch")
    task_id = package["content"]["mission"]["task_id"]
    record = svc.queue.get(task_id)
    results = {k: False for k in ACCEPTANCE_CRITERIA}
    try:
        live = content_from_record(record)
        results["C0_PACKAGE_CURRENT"] = (content_digest(live) == package["content_digest"] == content_digest(package["content"]))
        params = record["action_params"]
        from core.research_extraction_handler import ResearchExtractionHandler
        results["C1_SOURCE_BOUND"] = bool(ResearchExtractionHandler().verify(record, json.dumps(params["extraction"])).passed)
        digest = hashlib.sha256(json.dumps(params["source_lines"], ensure_ascii=False, sort_keys=True,
                                           separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()
        results["C2_SOURCE_DIGEST"] = digest == params.get("source_sha256")
        results["C3_NO_EXECUTION"] = (params.get("execution_authorized") is False
                                      and not record["result_packet"].get("files_changed"))
        try:
            svc.queue._check_proposal_integrity(record)
            results["C4_SEAL_INTACT"] = True
        except AssertionError:
            results["C4_SEAL_INTACT"] = False
        manifest = record["manifest"]
        results["C5_SCOPE"] = manifest.get("repo_scope") == "read-only" and manifest.get("premium_allowed") is False
    except (KeyError, TypeError, ValueError, AssertionError):
        pass
    failed = sorted(k for k, v in results.items() if not v)
    verdict = "REJECT" if failed else "APPROVE"
    reasons = (["failed criteria: " + ", ".join(failed)] if failed else
               ["All structural criteria hold on the live proposal."]) + ["SYNTHETIC structural review: not an independent review."]
    reviewer = {"subject_id": SYNTHETIC_REVIEWER_ID, "tenant_id": package["content"]["mission"]["tenant_id"] or "-",
                "proof_kind": "SYNTHETIC", "proof_id": "synthetic"}
    return _receipt(package, reviewer=reviewer, verdict=verdict, reasons=reasons, criteria=results, kind="SYNTHETIC")


def review_as_principal(package, reviewer, *, verdict, reasons, criteria_results):
    """A reviewer authenticated by session (scope `research_review`) answers for the package. Never the requester."""
    if not isinstance(reviewer, AdmittedPrincipal) or reviewer.proof_kind != PROOF_SESSION:
        raise PermissionError("authenticated reviewer session required")
    reviewer.check()
    if REVIEW_SCOPE not in reviewer.requested_kinds:
        raise PermissionError("research review scope required")
    if reviewer.subject_id == package["context"]["requester"]["subject_id"]:
        raise PermissionError("self approval refused")
    identity = {"subject_id": reviewer.subject_id, "tenant_id": reviewer.tenant_id,
                "proof_kind": reviewer.proof_kind, "proof_id": reviewer.proof_id}
    return _receipt(package, reviewer=identity, verdict=verdict, reasons=reasons, criteria=criteria_results, kind="PRINCIPAL")


def apply_review(svc, task_id, receipt, *, reviewer=None):
    """Record the decision a receipt justifies. Idempotent; refuses any receipt not bound to the live proposal."""
    validate_receipt(receipt)
    if receipt["task_id"] != task_id:
        raise ValueError("receipt is for another task")
    record = svc.queue.get(task_id)
    if record.get("action") != "research_extraction" or record.get("approval_effect") != "ACCEPT_ONLY":
        raise ValueError("not a reviewable extraction")
    created_by = record["manifest"].get("created_by")
    if receipt["review_kind"] == "PRINCIPAL":
        if not isinstance(reviewer, AdmittedPrincipal) or reviewer.proof_kind != PROOF_SESSION:
            raise PermissionError("authenticated reviewer session required")
        reviewer.check()
        if REVIEW_SCOPE not in reviewer.requested_kinds:
            raise PermissionError("research review scope required")
        who = receipt["reviewer"]
        if who["subject_id"] != reviewer.subject_id or who["proof_id"] != reviewer.proof_id:
            raise PermissionError("receipt reviewer is not the presented principal")
        if resolve_authenticated_scope(reviewer.subject_id).owner == created_by:
            raise PermissionError("self approval refused")
    else:
        if reviewer is not None:
            raise PermissionError("a synthetic receipt takes no principal")
        if created_by == "jarvis:" + SYNTHETIC_REVIEWER_ID:
            raise PermissionError("self approval refused")
    if (content_digest(content_from_record(record)) != receipt["content_digest"]
            or proposal_fingerprint(record) != receipt["proposal_fingerprint"]):
        raise ValueError("receipt does not match the live proposal")
    svc.queue._check_proposal_integrity(record)
    updated, changed = svc.queue.decide_accept_only_bound(task_id, receipt["verdict"], receipt)
    state = updated["state"]
    # Repair on repeat: the decision is durable before the ledger event, so a repeat must still leave exactly one event.
    svc.ledger.append_once(DECISION_EVENT[state], task_id, {
        "approval_effect": "ACCEPT_ONLY", "resulting_state": state, "receipt_digest": receipt["receipt_digest"],
        "review_kind": receipt["review_kind"], "independence": receipt["independence"],
        "reviewer_subject_id": receipt["reviewer"]["subject_id"], "execution_authorized": False},
        actor="research_review_v1", dedupe_key=decision_event_key(updated),
        legacy_match=legacy_decision_match(task_id, state))
    return {"task_id": task_id, "state": state, "changed": changed, "receipt_digest": receipt["receipt_digest"],
            "independence": receipt["independence"], "execution_authorized": False}
