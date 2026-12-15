"""Gate the proposal reconciler onto Jarvis startup and resume.

Desktop Accelerator 01 exposes reconcile_proposal_events as a call. VEGETA
section C says that call is not a startup hook, and that ordinary ledger
appends are not under the same exclusive writer as append_once. This module
is the hook. It does not append, and it does not repair, until every ledger
writer shares one qualified serialization.
"""
from __future__ import annotations


def writers_qualified(ledger) -> bool:
    """True only when ordinary append and append_once share one cross-process writer.

    EventLedger.append takes a process-local RLock. That lock does not cover
    another process. append_once is absent on this ledger. Either gap keeps
    the reconciler inactive.
    """
    if ledger is None or not hasattr(ledger, "append_once"):
        return False
    return bool(getattr(ledger, "cross_process_writer", False))


MODE_ENV = "NEXUS_STARTUP_RECONCILE"        # explicit opt-in: unset/anything else = off; "observe" = dry run; "apply" = repair
GRACE_SECONDS = 60.0                         # operational grace period for submits still in flight (see task_lifecycle_reconciler)


def configured_mode(mode=None) -> str:
    import os
    value = str(mode if mode is not None else os.environ.get(MODE_ENV, "")).strip().lower()
    return value if value in ("observe", "apply") else "off"


def observe(queue, ledger, phase: str, *, mode=None, min_age_seconds=None) -> dict:
    """Record that startup or resume reached the reconciler.

    Default (no opt-in): never writes, as before. With an explicit opt-in the lifecycle and decision reconcilers run: "observe" only reports, "apply"
    appends the missing creation/placement events through append_once. It never invents history, never writes the queue, and a reconciler error is
    reported (reason RECONCILE_ERROR) instead of stopping Jarvis from starting."""
    qualified = writers_qualified(ledger)
    before = _size(ledger)
    report = {
        "phase": phase,
        "activated": False,
        "applied": False,
        "writes": 0,
        "checked": 0,
        "reason": "READY" if qualified else "LEDGER_WRITER_SERIALIZATION_UNQUALIFIED",
    }
    if not qualified:
        report["ledger_bytes"] = before
        return report
    chosen = configured_mode(mode)
    if chosen == "off":
        report["reason"] = "ACTIVATION_WITHHELD"
        report["ledger_bytes"] = _size(ledger)
        return report
    apply = chosen == "apply"
    report["mode"] = chosen
    if min_age_seconds is None:
        min_age_seconds = GRACE_SECONDS
    try:
        from .task_lifecycle_reconciler import reconcile_lifecycle
        from .decision_reconciler import reconcile as reconcile_decisions
        life = reconcile_lifecycle(queue, ledger, apply=apply, min_age_seconds=min_age_seconds)
        decisions = reconcile_decisions(queue, ledger, apply=apply)
    except Exception as exc:                                   # startup must not die because the repair could not run
        report["reason"] = "RECONCILE_ERROR"
        report["error"] = type(exc).__name__
        report["ledger_bytes"] = _size(ledger)
        return report
    count = lambda value: len(value) if isinstance(value, (list, tuple, set, dict)) else int(value or 0)  # noqa: E731
    report.update({"activated": True, "applied": apply, "checked": life["checked"], "missing": len(life["missing"]),
                   "deferred": len(life["deferred"]), "unrecoverable": len(life["unrecoverable"]), "orphan_events": len(life["orphan_events"]),
                   "writes": len(life["appended"]) + count(decisions.get("appended", 0)), "reason": "APPLIED" if apply else "OBSERVED"})
    report["ledger_bytes"] = _size(ledger)
    return report


def _size(ledger) -> int:
    path = getattr(ledger, "path", None)
    if not path:
        return 0
    try:
        import os
        return os.path.getsize(path) if os.path.exists(path) else 0
    except OSError:
        return 0
