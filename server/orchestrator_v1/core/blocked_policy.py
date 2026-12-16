"""Operational Gate 03 / Mission K - Non-Blocking Execution Policy as a native capability. NO second queue.

Everything lives in the EXISTING TaskQueue record (state BLOCKED + a `block` field); the dispatcher keeps claiming other work because
`claim_next`/`next_runnable` only ever see QUEUED tasks. This module only adds the missing half: knowing WHY a task is blocked, what it is
waiting for, and resuming it exactly once when - and only when - a NEW condition holds.

  block()      record reason + explicit needs (idempotent: the same block twice is a no-op, no write, no counter bump).
  evaluate()   resume every blocked task whose needs are ALL satisfied now (probe(need) is True; unknown/raises = unsatisfied = fail closed).
               Atomic with the queue's own cross-process write transaction, so two evaluators resume a task once; the ledger event is
               idempotent. A task blocked again on the SAME needs after two resumes stops auto-resuming (no repetitive retries).
  report()     what is blocked, on what, what waits behind it, and which work is independent and runnable.
  delegate_once()  record one delegate for a blocked task, only if the caller proves authorisation; a second, different delegate is refused.

NEVER auto-resumed (fail closed): a task carrying `recovery` (orphaned/ambiguous execution may already have had an effect), a BLOCKED task
that this policy did not block, one whose block has `auto_resume` False, and anything not BLOCKED. Resuming never grants authority: it only
returns the task to QUEUED where the dispatcher's own admission still decides."""
import hashlib
import json
import re
import time

REASONS = ("DEPENDENCY", "RESOURCE", "AUTHORIZATION", "ENDPOINT", "REVIEW", "ENVIRONMENT")
_NEED = re.compile(r"^(task|resource|authorization|endpoint|review|env):[A-Za-z0-9_.:@<>=\-]{1,100}$")
RESOURCE_MODEL_LOAD = "resource:model_load"
MAX_NEEDS = 8
MAX_HISTORY = 20
MAX_SAME_FINGERPRINT_RESUMES = 2
_BLOCKABLE_FROM = frozenset({"CREATED", "QUEUED", "WAITING_DEPENDENCY", "RUNNING"})
_ADOPTABLE_ERRORS = (None, "AUTHORIZATION_PERIMETER")


def fingerprint(reason, needs):
    body = json.dumps({"reason": reason, "needs": sorted(needs)}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _clean(reason, needs):
    if reason not in REASONS:
        raise ValueError("reason")
    if not isinstance(needs, (list, tuple)) or not 1 <= len(needs) <= MAX_NEEDS:
        raise ValueError("needs")
    out = sorted(set(needs))
    if len(out) != len(needs) or any(not isinstance(n, str) or not _NEED.fullmatch(n) for n in out):
        raise ValueError("need syntax")
    return out


class NonBlockingPolicy:
    def __init__(self, queue, ledger=None, probe=None, clock=time.time):
        self.queue = queue
        self.ledger = ledger
        self.probe = probe
        self.clock = clock
        self.last = {"resumed": [], "waiting": [], "unresumable": []}

    # ------------------------------------------------------------------ conditions
    def _satisfied(self, need, data, cache):
        if need in cache:
            return cache[need]
        value = False
        try:
            if need.startswith("task:"):
                _, task, state = need.split(":", 2)
                value = (data.get(task) or {}).get("state") == state
            elif need == RESOURCE_MODEL_LOAD:
                # Canonical lease, not a caller probe: the same answer the model call itself will get. Fail closed on anything but True.
                # WF-04: the lease AND the model admission (resident state + RAM) that the call itself applies.
                try:
                    from core import ollama_worker          # the module the orchestrator itself calls through
                except ImportError:
                    from . import ollama_worker
                value = ollama_worker.model_admission(ollama_worker.DEFAULT_MODEL)[0] is True
            elif self.probe is not None:
                value = self.probe(need) is True
        except Exception:
            value = False
        cache[need] = value
        return value

    def _log(self, event_type, task_id, payload, key):
        if self.ledger is not None:
            self.ledger.append_once(event_type, task_id, payload, actor="non_blocking_policy", dedupe_key=key)

    @staticmethod
    def until_from_iso(iso_deadline):
        """TC-07: converts an EXISTING absolute deadline (the multi-stage plan's `task_absolute_deadline_at`, itself configured by NEXUS_TASK_ABSOLUTE_DEADLINE)
        into the `until` this policy enforces. It introduces no threshold: no deadline in, None out (the wait stays unbounded, as before)."""
        if not iso_deadline:
            return None
        from datetime import datetime, timezone
        value = datetime.fromisoformat(str(iso_deadline))
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp()

    # ------------------------------------------------------------------ block
    def block(self, task_id, reason, needs, detail=None, until=None):
        needs = _clean(reason, needs)
        fp = fingerprint(reason, needs)
        with self.queue._write_transaction():
            record = self.queue.get(task_id)
            state = record["state"]
            existing = record.get("block")
            if state == "BLOCKED":
                if existing and existing.get("fingerprint") == fp:
                    return {"status": "UNCHANGED", "fingerprint": fp}
                if not existing and (record.get("recovery") or record.get("dispatch_last_error") not in _ADOPTABLE_ERRORS):
                    return {"status": "REFUSED", "why": "ambiguous or unknown block: not adopted"}
            elif state not in _BLOCKABLE_FROM:
                return {"status": "REFUSED", "why": "state %s cannot be blocked" % state}
            history = list((existing or {}).get("history") or record.get("block_history") or [])
            same = sum(1 for h in history if h.get("fingerprint") == fp)
            block = {"reason": reason, "needs": needs, "fingerprint": fp, "since": self.clock(),
                     "auto_resume": same < MAX_SAME_FINGERPRINT_RESUMES, "attempts": same, "history": history[-MAX_HISTORY:]}
            if detail is not None:
                block["detail"] = str(detail)[:120]
            if until is not None:
                block["until"] = until
            if state == "BLOCKED":
                self.queue.annotate(task_id, block=block, dispatch_last_error="%s:%s" % (reason, fp[:12]))
            else:
                self.queue.transition(task_id, "BLOCKED", block=block, dispatch_last_error="%s:%s" % (reason, fp[:12]))
        self._log("TASK_BLOCKED", task_id, {"reason": reason, "needs": needs, "fingerprint": fp, "auto_resume": block["auto_resume"]},
                  "nbp-block-%s-%s" % (task_id, fp[:16]))
        return {"status": "BLOCKED", "fingerprint": fp, "auto_resume": block["auto_resume"]}

    # ------------------------------------------------------------------ evaluate / resume
    def evaluate(self):
        resumed, waiting, unresumable = [], [], []
        cache = {}
        with self.queue._write_transaction():
            data = self.queue._load()
            candidates = [r for r in data.values() if r.get("state") == "BLOCKED"]
            for record in sorted(candidates, key=lambda r: r["task_id"]):
                task_id, block = record["task_id"], record.get("block")
                if record.get("recovery") or not block or not block.get("auto_resume", False):
                    unresumable.append(task_id)
                    continue
                if block.get("until") is not None and self.clock() >= block["until"]:
                    # TC-07: a wait that outlived its deadline is made OBSERVABLE (one event, existing TASK_BLOCKED type: no schema change) and is never
                    # auto-resumed. It stays BLOCKED for the owner: an expired wait is not a licence to repeat anything.
                    self._log("TASK_BLOCKED", task_id, {"reason": "WAIT_DEADLINE_EXPIRED", "fingerprint": block["fingerprint"], "until": block["until"],
                                                        "auto_resume": False}, "nbp-expired-%s-%s" % (task_id, block["fingerprint"][:16]))
                    unresumable.append(task_id)
                    continue
                if not all(self._satisfied(n, data, cache) for n in block["needs"]):
                    waiting.append(task_id)
                    continue
                attempts = int(block.get("attempts", 0)) + 1
                history = (block.get("history") or []) + [{"fingerprint": block["fingerprint"], "resumed_at": self.clock(), "attempt": attempts}]
                # Intent first, idempotent: a crash between the event and the transition re-logs the SAME event on the next pass
                # (one event, never zero); the transition below is the single point of change.
                self._log("RETRY_STARTED", task_id, {"reason": "NON_BLOCKING_RESUME", "fingerprint": block["fingerprint"], "attempt": attempts},
                          "nbp-resume-%s-%s-%d" % (task_id, block["fingerprint"][:16], attempts))
                self.queue.transition(task_id, "QUEUED", block=None, dispatch_last_error=None,
                                      block_history=history[-MAX_HISTORY:])
                resumed.append((task_id, block["fingerprint"], attempts))
        self.last = {"resumed": [t for t, _, _ in resumed], "waiting": waiting, "unresumable": unresumable}
        return self.last

    # ------------------------------------------------------------------ report
    def report(self):
        data = {r["task_id"]: r for r in self.queue.list_all()}
        blocked = {t: r for t, r in data.items() if r["state"] == "BLOCKED"}

        def waits_on(task, seen=()):
            return [t for t, r in data.items() if task in r.get("dependencies", []) and t not in seen
                    and r["state"] not in ("COMPLETED", "FAILED", "CANCELLED")]
        rows = []
        for task_id, record in sorted(blocked.items()):
            block = record.get("block") or {}
            behind, frontier = [], [task_id]
            while frontier:
                current = frontier.pop()
                for child in waits_on(current, tuple(behind)):
                    behind.append(child)
                    frontier.append(child)
            rows.append({"task_id": task_id, "managed": bool(block), "reason": block.get("reason"), "needs": block.get("needs", []),
                         "auto_resume": bool(block.get("auto_resume", False)) and not record.get("recovery"),
                         "ambiguous_recovery": bool(record.get("recovery")), "waiting_behind_it": sorted(behind)})
        stuck = {t for row in rows for t in row["waiting_behind_it"]} | set(blocked)
        independent = sorted(t for t, r in data.items() if r["state"] == "QUEUED" and t not in stuck
                             and all((data.get(d) or {}).get("state") == "COMPLETED" for d in r.get("dependencies", [])))
        return {"blocked": rows, "independent_runnable": independent}

    # ------------------------------------------------------------------ delegation (advisory record, caller proves authorisation)
    def delegate_once(self, task_id, executor, authorized):
        if not isinstance(executor, str) or not re.fullmatch(r"[A-Za-z0-9_.:\-]{1,60}", executor):
            raise ValueError("executor")
        with self.queue._write_transaction():
            record = self.queue.get(task_id)
            if record["state"] not in ("BLOCKED", "QUEUED"):
                return {"status": "REFUSED", "why": "state"}
            current = record.get("delegated_to")
            if current not in (None, executor):
                return {"status": "CONFLICT", "delegated_to": current}
            if current == executor:
                return {"status": "UNCHANGED"}
            try:
                allowed = authorized(task_id, executor) is True
            except Exception:
                allowed = False
            if not allowed:
                return {"status": "REFUSED", "why": "not authorised"}
            self.queue.annotate(task_id, delegated_to=executor)
        return {"status": "DELEGATED"}
