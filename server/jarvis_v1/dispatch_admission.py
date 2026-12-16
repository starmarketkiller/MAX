"""TC-01 / VEGETA WF-05 finding: the main dispatcher (app.JARVIS_DISPATCHER) was built WITHOUT `admit`, so it ran every claimed task with no authorisation perimeter
and no effect gate. This module builds the `admit(task_id)` the dispatcher already knows how to use, from the authority the runtime ALREADY applies at effect time
(principal_admission.admit_from_claim -> claim held, not released, not expired, task active, task authorised for the server's owner scope via task_authorization).
No new registry, no new identity, no declared label: the proof is the claim the dispatcher itself just took, re-verified at the source.

Asked twice by the dispatcher (before execution, and as `effect_gate` right before an effect), so revocation, expiry and STOP take effect during execution.
Fail-closed: anything that cannot be verified is a refusal.  Owner STOP (ProtectiveState) is composed only when the operator CONFIGURED a state file; a configured
but unreadable file is STOP (the existing semantics), an unconfigured one is not a stop.  `NEXUS_DISPATCH_ADMISSION=off` is the explicit operator rollback and is
reported, never a default; any other unknown value enforces."""
from __future__ import annotations

import os

MODE_ENV = "NEXUS_DISPATCH_ADMISSION"
STATE_ENV = "NEXUS_PROTECTIVE_STATE"
KIND = "dispatch"


def claim_admit(queue):
    from jarvis_v1.principal_admission import admit_from_claim

    def admit(task_id):
        try:
            claim = queue.get(task_id).get("dispatch_claim")
            token = claim.get("token") if isinstance(claim, dict) else None
            principal = admit_from_claim(queue, task_id, token or "", kinds=(KIND,))
            principal.check(full=True)
            return True
        except Exception:  # noqa: BLE001 - AdmissionDenied, unknown task, unreadable queue: all closed
            return False
    return admit


def dispatch_admission_mode(mode=None):
    value = str(mode if mode is not None else os.environ.get(MODE_ENV, "enforce")).strip().lower()
    return "off" if value == "off" else "enforce"


def build_dispatch_admit(queue, *, mode=None, state_path=None):
    """-> callable(task_id) -> bool, or None only for the explicit operator rollback `off`."""
    if dispatch_admission_mode(mode) == "off":
        return None
    base = claim_admit(queue)
    path = state_path if state_path is not None else (os.environ.get(STATE_ENV) or None)
    if path is None:
        return base
    from jarvis_v1.protective_state import ProtectiveState
    state = ProtectiveState(path)

    def admit(task_id):
        if state.stopped():
            return False
        return base(task_id) is True
    return admit
