"""Pure contracts for source-bound research review. No I/O, stdlib only.

A package is what the requester asks to have reviewed. A receipt is a reviewer's answer, bound to the exact
package content and to the queue's proposal seal. Digests are canonical-JSON sha256.

A receipt is integrity-bound, not signed: reviewer authenticity comes from the live admitted principal at decision
time (see jarvis_v1.research_review.apply_review). A SYNTHETIC receipt is a deterministic structural check and is never
an independent review."""
import hashlib
import json
import re

PACKAGE_SCHEMA = "RESEARCH_REVIEW_PACKAGE_V1"
RECEIPT_SCHEMA = "RESEARCH_REVIEW_RECEIPT_V1"
VERDICTS = ("APPROVE", "REJECT")
REVIEW_KINDS = ("SYNTHETIC", "PRINCIPAL")
INDEPENDENCE = {"SYNTHETIC": "SYNTHETIC_ONLY", "PRINCIPAL": "AUTHENTICATED_DISTINCT_PRINCIPAL"}
SYNTHETIC_REVIEWER_ID = "synthetic-reviewer-v1"
DECISION_EVENT = {"PROPOSAL_ACCEPTED": "APPROVAL_GRANTED", "PROPOSAL_REJECTED": "APPROVAL_REJECTED"}

_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_RECEIPT_KEYS = frozenset({"schema", "task_id", "package_digest", "content_digest", "proposal_fingerprint", "reviewer",
                           "verdict", "reasons", "criteria_results", "review_kind", "independence", "issued_at",
                           "receipt_digest"})
_REVIEWER_KEYS = frozenset({"subject_id", "tenant_id", "proof_kind", "proof_id"})


def canonical_digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode("utf-8")).hexdigest()


def content_digest(content) -> str:
    return canonical_digest({"schema": PACKAGE_SCHEMA + ":content", "content": content})


def package_digest(package) -> str:
    return canonical_digest({k: v for k, v in package.items() if k != "package_digest"})


def receipt_digest(receipt) -> str:
    """Excludes issued_at, so re-issuing the same review yields the same digest and a retry is idempotent."""
    return canonical_digest({k: v for k, v in receipt.items() if k not in {"receipt_digest", "issued_at"}})


def _text(value, limit):
    return isinstance(value, str) and 0 < len(value) <= limit


def validate_receipt(receipt) -> None:
    """Strict structural validation. Raises ValueError(code). Never trusts the stored digest."""
    if not isinstance(receipt, dict) or set(receipt) != _RECEIPT_KEYS:
        raise ValueError("RECEIPT_SHAPE")
    if receipt["schema"] != RECEIPT_SCHEMA:
        raise ValueError("RECEIPT_SCHEMA")
    if not _text(receipt["task_id"], 128) or not _text(receipt["issued_at"], 64):
        raise ValueError("RECEIPT_FIELDS")
    for name in ("package_digest", "content_digest", "proposal_fingerprint", "receipt_digest"):
        if not isinstance(receipt[name], str) or not _HEX64.fullmatch(receipt[name]):
            raise ValueError("RECEIPT_DIGEST_FORMAT")
    reviewer = receipt["reviewer"]
    if not isinstance(reviewer, dict) or set(reviewer) != _REVIEWER_KEYS or not all(_text(v, 128) for v in reviewer.values()):
        raise ValueError("RECEIPT_REVIEWER")
    if receipt["verdict"] not in VERDICTS or receipt["review_kind"] not in REVIEW_KINDS:
        raise ValueError("RECEIPT_ENUM")
    if receipt["independence"] != INDEPENDENCE[receipt["review_kind"]]:
        raise ValueError("RECEIPT_INDEPENDENCE")
    reasons = receipt["reasons"]
    if not isinstance(reasons, list) or not 1 <= len(reasons) <= 8 or not all(_text(r, 300) for r in reasons):
        raise ValueError("RECEIPT_REASONS")
    crit = receipt["criteria_results"]
    if (not isinstance(crit, dict) or not 1 <= len(crit) <= 16
            or not all(_text(k, 64) and type(v) is bool for k, v in crit.items())):
        raise ValueError("RECEIPT_CRITERIA")
    if receipt["verdict"] == "APPROVE" and not all(crit.values()):
        raise ValueError("RECEIPT_APPROVE_WITH_FAILED_CRITERIA")
    if receipt["review_kind"] == "SYNTHETIC" and (reviewer["subject_id"] != SYNTHETIC_REVIEWER_ID
                                                  or reviewer["proof_kind"] != "SYNTHETIC"):
        raise ValueError("RECEIPT_SYNTHETIC_IDENTITY")
    if receipt["review_kind"] == "PRINCIPAL" and reviewer["proof_kind"] == "SYNTHETIC":
        raise ValueError("RECEIPT_PRINCIPAL_IDENTITY")
    if receipt["receipt_digest"] != receipt_digest(receipt):
        raise ValueError("RECEIPT_DIGEST_MISMATCH")


# --- ledger event identity (shared by queue-side recording, the reconciler and the orchestrator) -------------------
def proposal_fingerprint(record) -> str:
    marker = record.get("proposal_seal") or record.get("idempotency") or {}
    return str(marker.get("request_fingerprint") or "")


def required_event_key(task_id, fingerprint) -> str:
    return "required:" + canonical_digest({"task_id": task_id, "proposal_fingerprint": fingerprint})


def decision_event_key(record) -> str:
    """Stable identity of one durable decision. Bound decisions use the receipt digest; legacy ones decided_at."""
    receipt = record.get("review_receipt")
    decision = record.get("proposal_decision") or {}
    ident = ({"receipt_digest": receipt.get("receipt_digest")} if isinstance(receipt, dict)
             else {"decided_at": decision.get("decided_at")})
    return "decision:" + canonical_digest({"task_id": record["task_id"], "state": record["state"], **ident})


def legacy_required_match(task_id, source_sha256):
    def match(event):
        payload = event.get("payload") or {}
        return (event.get("event_type") == "APPROVAL_REQUIRED" and event.get("task_id") == task_id
                and payload.get("source_sha256") == source_sha256)
    return match


def legacy_decision_match(task_id, state):
    def match(event):
        payload = event.get("payload") or {}
        return (event.get("event_type") == DECISION_EVENT.get(state) and event.get("task_id") == task_id
                and payload.get("resulting_state") == state)
    return match
