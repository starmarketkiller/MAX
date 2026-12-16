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


BRIDGE_STATE = "WAITING_PROVIDER"


def owner_admit(queue):
    """TC-02: authority for a task that left the dispatcher and waits for a local-agent bridge. The dispatcher claim is released by then, so the proof is the
    task itself: it must still be waiting for a provider AND be authorised for the server's owner scope (task_authorization, same rule as the claim path)."""
    from jarvis_v1.principal_admission import _owner_scope
    from jarvis_v1.task_authorization import authorize_task_access

    def admit(task_id):
        try:
            record = queue.get(task_id)
            if record.get("state") != BRIDGE_STATE:
                return False
            return bool(authorize_task_access(queue, record, _owner_scope()).allowed)
        except Exception:  # noqa: BLE001 - unknown task, unreadable queue, unreadable scope: closed
            return False
    return admit


REQUIRED_ENV = "NEXUS_PROTECTIVE_STATE_REQUIRED"


def state_required(value=None):
    """TC-04: opt-in. True only for an explicit truthy value; the default stays 'not required' (no change for existing deployments)."""
    raw = os.environ.get(REQUIRED_ENV) if value is None else value
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


def config_witness(ledger, *, mode=None, state_path=None, layer="dispatcher"):
    """TC-04: ONE canonical event per process start recording how the perimeter is configured, so a rollback (`off`), a missing STOP state or a required
    but absent state is verifiable from the ledger and not only from an environment variable. No path, no secret: booleans and enums only."""
    path = state_path if state_path is not None else (os.environ.get(STATE_ENV) or None)
    return ledger.append("TOOL_USED", None, {"tool": "dispatch_admission_config", "layer": layer, "authority_check": "OFF" if dispatch_admission_mode(mode) == "off" else "ENFORCED",
                                              "protective_state": "CONFIGURED" if path else ("REQUIRED_MISSING" if state_required() else "NONE")},
                         actor="dispatch_admission")


def dispatch_admission_mode(mode=None):
    value = str(mode if mode is not None else os.environ.get(MODE_ENV, "enforce")).strip().lower()
    return "off" if value == "off" else "enforce"


def build_dispatch_admit(queue, *, mode=None, state_path=None, base=None):
    """-> callable(task_id) -> bool. `base` replaces the claim proof (the bridge uses owner_admit).
    TC-03: the explicit rollback `off` removes the AUTHORITY check only. A configured owner STOP is never part of what is rolled back: with `off` and a
    configured state the result is a STOP-only admit; with `off` and no state it is None (no perimeter at all, as before)."""
    off = dispatch_admission_mode(mode) == "off"
    base = None if off else (base if base is not None else claim_admit(queue))
    path = state_path if state_path is not None else (os.environ.get(STATE_ENV) or None)
    if path is None:
        if state_required():
            return lambda task_id: False        # TC-04: a state is REQUIRED but none is configured: fail closed, RUN is never invented
        return base
    from jarvis_v1.protective_state import ProtectiveState
    state = ProtectiveState(path)
    if base is None:
        return lambda task_id: state.stopped() is False

    def admit(task_id):
        if state.stopped():
            return False
        return base(task_id) is True
    return admit
