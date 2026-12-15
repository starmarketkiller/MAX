"""Gate 03 / H: thin composition of the EXISTING gates around one bounded OpenJarvis pilot mission. No second governor, queue or evidence store.

Admission order (each step reuses what already exists):
  protective state (stopped?)  ->  resource admission (only for LOCAL_INFERENCE: canonical heavy-lease holder + RAM/commit gates through
  resource_lease.model_load_allowed and resource_plan.select_coding_model)  ->  the mission (agent bound to a delegation + ConsumptionGate)
  ->  result packet (evidence_packet.fixture_packet).

What a result means is stated in `mode` and never inflated: a scripted engine is SYNTHETIC_ENGINE, a mission with no model is DETERMINISTIC, a real local
model is LOCAL_INFERENCE. There is no REAL_PROVIDER mode: NEXUS components make no premium/provider call. `real_result` and `independent_review` are
always False here - an effect on a trusted fixture is not a business result and a packet is not an independent attestation."""
MODES = ("DETERMINISTIC", "LOCAL_INFERENCE", "SYNTHETIC_ENGINE")


def _row(status, mode, *, called=False, packet=None, reason=None):
    return dict(status=status, mode=mode, model_called=called, real_result=False, independent_review=False, reason=reason, packet=packet)


def guarded_admit(base_admit, state):
    """The dispatcher's `admit` with the owner's RUN/STOP state composed in. It is asked before execution AND again right before an effect
    is published (COG-03/C), so a STOP stops a mission both before it starts and at the moment it would write. Unreadable state = STOP."""
    def admit(task_id):
        if state.stopped():
            return False
        return base_admit(task_id) is True
    return admit


def run_bounded(run, packet, *, mode, state, measure=None):
    if mode not in MODES:
        raise ValueError("mode")
    if state.stopped():
        return _row("BLOCKED", mode, reason="PROTECTIVE_STATE")
    if mode == "LOCAL_INFERENCE":
        from jarvis_v1.cache_pilot.reserved_batch import reserved_resource_ready
        if measure is None or reserved_resource_ready(measure) is not True:
            return _row("DEFERRED", mode, reason="RESOURCE_NOT_ADMITTED")
    try:
        result = run()
    except Exception:
        # one attempt only: an uncertain outcome is reconciled, never retried automatically
        return _row("FAILED", mode, called=mode == "LOCAL_INFERENCE", reason="MISSION_ERROR")
    built = packet(result)
    ok = built.get("decision") == "FIXTURE_EFFECT_OBSERVED"
    return _row("EFFECT_OBSERVED" if ok else "RECONCILIATION_REQUIRED", mode, called=mode == "LOCAL_INFERENCE", packet=built)
