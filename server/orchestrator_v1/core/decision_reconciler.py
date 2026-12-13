"""Idempotent reconciliation between the TaskQueue (durable state) and the Event Ledger (activity record).

The queue persists a proposal or a decision BEFORE the ledger event is appended, so a process can stop in between and
leave a durable state with no event. This module repairs that window without a second store: it reads the queue, derives
the events that durable state implies, and appends the missing ones through EventLedger.append_once (cross-process
exclusive, deduplicated by a stable key).

It never writes to the queue, never trusts a record whose seal or extraction no longer verifies (such a record gets no
event: the ledger must not launder a tampered result), and never deletes anything (the ledger is append-only, so
duplicates are reported, not removed)."""
import hashlib
import json

from core.review_receipt import (decision_event_key, legacy_decision_match, legacy_required_match,
                                 proposal_fingerprint, required_event_key, DECISION_EVENT)

_LIVE_STATES = {"WAITING_APPROVAL", "PROPOSAL_ACCEPTED", "PROPOSAL_REJECTED"}


def _verify_record(queue, record):
    """Raise on any tampering of the seal or of a research extraction. Pure reads."""
    queue._check_proposal_integrity(record)
    if record.get("action") == "research_extraction" or "extraction" in (record.get("action_params") or {}):
        from core.research_extraction_handler import ResearchExtractionHandler
        params = record["action_params"]
        digest = hashlib.sha256(json.dumps(params["source_lines"], ensure_ascii=False, sort_keys=True,
                                           separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()
        if digest != params.get("source_sha256") or params.get("execution_authorized") is not False:
            raise AssertionError("extraction binding changed")
        if not ResearchExtractionHandler().verify(record, json.dumps(params["extraction"])).passed:
            raise AssertionError("extraction quotes changed")


def _expected(record):
    """Events the durable state implies: (event_type, dedupe_key, payload, legacy_match)."""
    task_id, state = record["task_id"], record["state"]
    params = record.get("action_params") or {}
    out = []
    if record.get("action") == "research_extraction" and params.get("source_sha256"):
        out.append(("APPROVAL_REQUIRED", required_event_key(task_id, proposal_fingerprint(record)),
                    {"approval_effect": "ACCEPT_ONLY", "source_sha256": params["source_sha256"],
                     "execution_authorized": False, "reconciled": True},
                    legacy_required_match(task_id, params["source_sha256"])))
    if state in DECISION_EVENT:
        payload = {"approval_effect": "ACCEPT_ONLY", "resulting_state": state, "reconciled": True}
        receipt = record.get("review_receipt")
        if isinstance(receipt, dict):
            payload.update(receipt_digest=receipt.get("receipt_digest"), review_kind=receipt.get("review_kind"),
                           independence=receipt.get("independence"))
        out.append((DECISION_EVENT[state], decision_event_key(record), payload,
                    legacy_decision_match(task_id, state)))
    return out


def _count(events, task_id, event_type, key, legacy_match):
    return sum(1 for e in events if e.get("task_id") == task_id and e.get("event_type") == event_type
               and ((e.get("payload") or {}).get("dedupe_key") == key or legacy_match(e)))


def reconcile(queue, ledger, *, apply=True):
    """Return a report. With apply=False nothing is written (dry run)."""
    report = {"checked": 0, "present": [], "appended": [], "missing": [], "duplicates": [], "tampered": [], "applied": bool(apply)}
    events = ledger.read_all()
    for record in queue.list_all():
        if record.get("approval_effect") != "ACCEPT_ONLY" or record.get("state") not in _LIVE_STATES:
            continue
        report["checked"] += 1
        task_id = record["task_id"]
        try:
            _verify_record(queue, record)
            specs = _expected(record)
        except (AssertionError, KeyError, TypeError, ValueError):
            report["tampered"].append(task_id)
            continue
        for event_type, key, payload, legacy in specs:
            n = _count(events, task_id, event_type, key, legacy)
            item = {"task_id": task_id, "event_type": event_type}
            if n > 1:
                report["duplicates"].append(dict(item, count=n))
            if n >= 1:
                report["present"].append(item)
            elif not apply:
                report["missing"].append(item)
            else:
                _event, created = ledger.append_once(event_type, task_id, payload, actor="decision_reconciler_v1",
                                                     dedupe_key=key, legacy_match=legacy)
                (report["appended"] if created else report["present"]).append(item)
    return report
