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


def observe(queue, ledger, phase: str) -> dict:
    """Record that startup or resume reached the reconciler. Never writes."""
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
    report["activated"] = False
    report["reason"] = "ACTIVATION_WITHHELD"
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
