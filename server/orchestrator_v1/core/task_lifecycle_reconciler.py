"""Idempotent reconciliation of ORDINARY task creation between the TaskQueue (durable) and the Event Ledger (activity record).

Gap (VEGETA ACC-01 finding 3): Orchestrator.submit / submit_idempotent persist the task in the queue BEFORE appending TASK_CREATED and
TASK_QUEUED/TASK_BLOCKED, and submit_idempotent does not recreate them when it returns created=False. A process that stops in between leaves a durable
task with no creation event, and a replay of the same request does not repair it. decision_reconciler covers only the research-proposal events.

This module repairs exactly that window and nothing more:
  * it only READS the queue (never writes to it) and appends through EventLedger.append_once (cross-process exclusive, stable dedupe key);
  * TASK_CREATED is implied by the existence of the record, so it is reconstructed for any task that has none;
  * the initial placement (TASK_QUEUED / TASK_BLOCKED) is reconstructed ONLY while the task still sits in that state; once the task has moved on the
    initial placement is not knowable and is reported in `unrecoverable`, never invented (the ledger must not launder a history it cannot prove);
  * an event that already exists, with or without a dedupe key (legacy), counts as present: nothing original is duplicated or replaced;
  * a malformed record is reported as `malformed` and gets no event;
  * events whose task is not in the queue are reported as `orphan_events` (never deleted: the ledger is append-only).
It does not handle research proposals/decisions (ACCEPT_ONLY records): decision_reconciler owns those."""
ACTOR = "task_lifecycle_reconciler_v1"
_PLACEMENT = {"QUEUED": "TASK_QUEUED", "WAITING_DEPENDENCY": "TASK_BLOCKED"}
_BEYOND_PLACEMENT = {"RUNNING", "WAITING_APPROVAL", "WAITING_PROVIDER", "COMPLETED", "FAILED", "BLOCKED", "ESCALATION_REQUIRED",
                     "WAITING_REVIEW_PROVIDER", "CANCELLED"}


def created_key(task_id):
    return "lifecycle-created:" + task_id


def completed_key(task_id): return "lifecycle-completed:" + task_id


def placement_key(task_id, event_type):
    return "lifecycle-placement:%s:%s" % (task_id, event_type)


def _valid(record):
    try:
        task_id = record["task_id"]
        manifest = record["manifest"]
        return (isinstance(task_id, str) and task_id.startswith("TASK_") and isinstance(manifest.get("title"), str)
                and isinstance(manifest.get("task_type"), str) and isinstance(record["state"], str))
    except (KeyError, TypeError, AttributeError):
        return False


def _any(_event):
    return True        # any original event of this type for this task already says "it happened": never add a second one


def _age_seconds(record, now):
    """Seconds since the task was created, or None when the timestamp is absent or unreadable (never guessed)."""
    from datetime import datetime, timezone
    raw = record.get("created_at")
    if not isinstance(raw, str):
        return None
    try:
        stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return (now - stamp).total_seconds()


def reconcile_lifecycle(queue, ledger, *, apply=True, min_age_seconds=0.0, now=None):
    """Return a report. With apply=False nothing is written (dry run).

    min_age_seconds is an OPERATIONAL grace period, not a fact about the system: the original submit persists the task and appends its events a moment
    later, and it appends with a plain append. A task younger than the grace period (or with an unreadable age) is reported as `deferred` and left alone, so
    a submit still in flight in another process cannot end up with a duplicate TASK_CREATED. 0 keeps the previous behaviour."""
    from datetime import datetime, timezone
    now = now or datetime.now(timezone.utc)
    report = {"checked": 0, "present": [], "appended": [], "missing": [], "unrecoverable": [], "malformed": [], "orphan_events": [],
              "deferred": [], "applied": bool(apply)}
    events = ledger.read_all()
    by_task = {}
    for event in events:
        by_task.setdefault(event.get("task_id"), set()).add(event.get("event_type"))
    records = queue.list_all()
    known = set()
    for record in records:
        if record.get("approval_effect") == "ACCEPT_ONLY":
            known.add(record.get("task_id"))
            continue
        if not _valid(record):
            report["malformed"].append(record.get("task_id") if isinstance(record, dict) else None)
            continue
        task_id, state = record["task_id"], record["state"]
        known.add(task_id)
        if min_age_seconds > 0:
            age = _age_seconds(record, now)
            if age is None or age < min_age_seconds:
                report["deferred"].append(task_id)
                continue
        report["checked"] += 1
        have = by_task.get(task_id, set())
        specs = [("TASK_CREATED", created_key(task_id),
                  {"title": record["manifest"]["title"], "task_type": record["manifest"]["task_type"], "reconciled": True})]
        placement = _PLACEMENT.get(state)
        if placement is not None:
            specs.append((placement, placement_key(task_id, placement),
                          {"reason": "dependencies pending" if placement == "TASK_BLOCKED" else "", "reconciled": True}))
        elif state in _BEYOND_PLACEMENT and not ({"TASK_QUEUED", "TASK_BLOCKED"} & have):
            report["unrecoverable"].append({"task_id": task_id, "event_type": "TASK_QUEUED|TASK_BLOCKED", "state": state})
        if state == "COMPLETED":
            # The completion event follows the durable state (orchestrator): a COMPLETED record PROVES the completion, so a missing event is rebuilt from it.
            specs.append(("TASK_COMPLETED", completed_key(task_id), {"reconciled": True, "reconstructed_from": "queue_state_COMPLETED"}))
        for event_type, key, payload in specs:
            item = {"task_id": task_id, "event_type": event_type}
            if event_type in have:
                report["present"].append(item)
            elif not apply:
                report["missing"].append(item)
            else:
                _event, created = ledger.append_once(event_type, task_id, payload, actor=ACTOR, dedupe_key=key, legacy_match=_any)
                (report["appended"] if created else report["present"]).append(item)
    for task_id, kinds in by_task.items():
        if task_id and task_id not in known and task_id.startswith("TASK_"):
            report["orphan_events"].append({"task_id": task_id, "event_types": sorted(kinds)})
    return report
