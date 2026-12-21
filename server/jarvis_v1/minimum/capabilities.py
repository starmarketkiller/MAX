"""FCC01 - existing NEXUS capabilities wired into the autonomous loop (successor candidate; the frozen one is untouched).

  * Capability Registry (orchestrator_v1/core/capability.py + agent_capability_registry_v1.json, bake-off evidence):
    every code mission must resolve at least one LOCAL agent demonstrated for the required capabilities, else it is
    refused (CAPABILITY_UNAVAILABLE). Premium agents never count. The deterministic Capability Graph match
    (jarvis_v1/capability_match.match_request) is recorded as a second, read-only opinion.
  * Trading action gate (jarvis_v1/trading_action_gate.py): every mission text (title, goal, contract, tests) is checked
    for broker effects; any hit refuses the mission (TRADING_ACTION_BLOCKED). Analysis and research stay allowed.
  * Deterministic worker (orchestrator_v1/core/deterministic_worker.py, TIER 0): missions declared deterministic run
    there with no inference at all.
Nothing here grants permissions or calls a model."""
import json

LOCAL_COST = ("FREE", "LOCAL_COMPUTE")
# loop capability vocabulary -> bake-off registry vocabulary (demonstrated capabilities)
REQUIRED_MAP = {"local_code_generation": "small_python_functions", "local_review": "json_structured_output"}


class CapabilityRefused(Exception):
    def __init__(self, reason, detail=None):
        super().__init__(reason)
        self.reason, self.detail = reason, detail or {}


def resolve(mission, manifest, registry=None):
    """Resolution record for the checkpoint; raises CapabilityRefused when no local demonstrated agent exists."""
    from orchestrator_v1.core import capability as cap
    reg = registry or cap.load_registry()
    out = {"registry_source": "orchestrator_v1/agent_capability_registry_v1.json", "roles": {}}
    for loop_cap in manifest.get("required_capabilities") or []:
        need = REQUIRED_MAP.get(loop_cap)
        if need is None:
            out["roles"][loop_cap] = {"provided_by": "deterministic (confine/AppContainer)" if loop_cap == "confined_tests" else "not mapped"}
            continue
        agents = cap.find_capable_agents(dict(manifest, task_type=manifest.get("task_type", "CODE"), required_capabilities=[need]), reg)
        local = [a["agent_id"] for a in agents if a.get("cost_class") in LOCAL_COST]
        out["roles"][loop_cap] = {"registry_capability": need, "local_agents": local,
                                  "premium_excluded": [a["agent_id"] for a in agents if a.get("cost_class") not in LOCAL_COST]}
        if not local:
            raise CapabilityRefused("CAPABILITY_UNAVAILABLE", out)
    out["graph_match"] = graph_opinion()
    return out


def graph_opinion():
    try:
        from pathlib import Path
        from jarvis_v1 import capability_graph as cg, capability_match as cm
        g = cg.build_capability_graph(Path(__file__).resolve().parents[3])
        m = cm.match_request(g, "code_change")
        return {"status": m.get("status"), "selected": m.get("selected"), "execution_authorized": m.get("execution_authorized"),
                "reason": str(m.get("reason"))[:200]}
    except Exception as e:  # noqa: BLE001 - second opinion only, never authority
        return {"status": "UNAVAILABLE", "reason": "%s: %s" % (type(e).__name__, str(e)[:160])}


def mission_texts(mission):
    mt = (mission.get("microtasks") or [{}])[0]
    c = mt.get("contract") or {}
    return [mission.get("title"), mission.get("goal"), mt.get("objective"), json.dumps(c.get("rules") or [], ensure_ascii=False),
            json.dumps(c.get("algorithm") or [], ensure_ascii=False), mt.get("acceptance_tests"), json.dumps(mission.get("deterministic") or {})]


def trading_action_check(mission):
    from jarvis_v1 import trading_action_gate as tag
    reason = tag.broker_effect_reason(*[t for t in mission_texts(mission) if t])
    if reason:
        raise CapabilityRefused("TRADING_ACTION_BLOCKED", {"reason": reason})
    return {"broker_effect": None, "gate": "jarvis_v1/trading_action_gate.py"}


DETERMINISTIC_ALLOWED = ("check_file_hash", "check_files_exist", "validate_json_schema", "verify_artifact")


def run_deterministic(spec):
    """TIER 0: a read-only deterministic action of the existing worker; no model, no write."""
    from orchestrator_v1.core import deterministic_worker as dw
    action, params = spec.get("action"), spec.get("params") or {}
    if action not in DETERMINISTIC_ALLOWED:
        raise CapabilityRefused("DETERMINISTIC_ACTION_NOT_ALLOWED", {"action": action})
    r = dw.execute(action, params)
    ok = bool(r.get("success")) and not r.get("errors")
    return {"action": action, "success": ok, "errors": r.get("errors"), "output": str(r.get("output"))[:2000],
            "files_read": r.get("files_read"), "files_changed": r.get("files_changed")}
