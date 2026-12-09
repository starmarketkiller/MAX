"""Deterministic capability selection. No model, no shell, no execution."""
from __future__ import annotations

from jarvis_v1.capability_graph import capability_index, provider_index

REQUESTS = {
    "consult_plan": {
        "case": "A",
        "title": "Consultazione di un piano",
        "required_capabilities": ("mission_plan_consult",),
        "prefer": "workflow",
        "read_only": True,
    },
    "repository_analysis": {
        "case": "B",
        "title": "Analisi tecnica di repository",
        "required_capabilities": ("mql5_static_analysis",),
        "prefer": "skill",
        "read_only": True,
    },
    "code_change": {
        "case": "C",
        "title": "Modifica di codice",
        "required_capabilities": ("complex_code_change", "multi_file_refactor", "small_python_functions"),
        "prefer": "agent",
        "read_only": False,
    },
}


def _read_only(provider: dict) -> bool:
    if provider["kind"] in {"skill", "workflow", "mcp"}:
        return provider["permissions"].get("tools") == ["read_file"]
    return provider["permissions"].get("file_access") == "NONE" and not provider["permissions"].get("terminal_access")


def _premium(provider: dict) -> bool:
    return provider["cost"]["declared_class"] in {"EXPENSIVE_PREMIUM", "CHEAP_PREMIUM"}


def _external(provider: dict) -> bool:
    return provider["kind"] == "agent" and not provider.get("local", False)


def match_request(graph: dict, request_id: str) -> dict:
    spec = REQUESTS.get(request_id)
    if spec is None:
        return {
            "request_id": request_id,
            "status": "UNKNOWN",
            "executable": False,
            "execution_authorized": False,
            "selected": None,
            "candidates": [],
            "excluded": [],
            "reason": "request is outside the explicit set",
        }
    providers = provider_index(graph)
    capabilities = capability_index(graph)
    required = spec["required_capabilities"]
    matched = []
    excluded = []
    for provider_id in sorted(providers):
        provider = providers[provider_id]
        offered = sorted(
            link["capability_id"] for link in graph["links"] if link["provider_id"] == provider_id)
        overlap = sorted(set(offered) & set(required))
        reasons = []
        if not overlap:
            reasons.append("required capability is not declared")
        if provider["evidence"]["blocked"]:
            reasons.append(provider["evidence"]["blocked"])
        if spec["read_only"] and not _read_only(provider):
            reasons.append("provider is not limited to read_file")
        if spec["prefer"] == "skill" and provider["kind"] != "skill" and overlap:
            reasons.append("a read-only skill is preferred")
        if spec["prefer"] == "workflow" and provider["kind"] != "workflow" and overlap:
            reasons.append("the objective requires the plan reader")
        if _premium(provider):
            reasons.append("premium provider is not authorized")
        if spec["case"] == "C" and _external(provider):
            reasons.append("external coding agent is not authorized")
        record = {
            "provider_id": provider_id,
            "kind": provider["kind"],
            "overlap": overlap,
            "declared": provider["evidence"]["declared"],
            "observed": provider["evidence"]["observed"],
            "tested": provider["evidence"]["tested"],
            "registry_resolution_tested": provider.get("registry_resolution_tested", False),
            "available": provider["evidence"]["available"],
            "blocked": provider["evidence"]["blocked"],
            "unknown": provider["evidence"]["unknown"],
            "cost": provider["cost"],
            "permissions": provider["permissions"],
            "executable": False,
            "execution_authorized": False,
        }
        if reasons:
            record["exclusion"] = reasons
            excluded.append(record)
        else:
            matched.append(record)
    matched.sort(key=lambda item: (not item["registry_resolution_tested"], item["provider_id"]))
    selected = matched[0] if matched else None
    if selected is not None:
        selected = dict(selected)
        selected["executable"] = False
        selected["selection_reason"] = _selection_reason(spec, selected)
    return {
        "request_id": request_id,
        "case": spec["case"],
        "title": spec["title"],
        "status": "RECOMMENDED" if selected else "NO_SELECTION",
        "required_capabilities": list(required),
        "capability_conflicts": [
            capabilities[item]["permission_conflict"] for item in required if item in capabilities
        ],
        "selected": selected,
        "candidates": matched,
        "excluded": excluded,
        "stages": {
            "registered": sorted(providers),
            "compatible": [row["provider_id"] for row in matched],
            "behavior_tested": [row["provider_id"] for row in matched if row["tested"]],
            "available": [row["provider_id"] for row in matched if row["available"]],
            "authorized": [],
            "selectable_for_execution": [],
        },
        "executable": False,
        "execution_authorized": False,
        "activity_executed": False,
        "reason": _selection_reason(spec, selected) if selected else "no provider satisfied the request without a block",
    }


def _selection_reason(spec: dict, selected: dict | None) -> str:
    if selected is None:
        return "no provider satisfied the request without a block"
    if spec["case"] == "A":
        return (
            "the plan reader is the compatible candidate; a generic read skill is not selected; "
            "matching does not authorize execution"
        )
    if spec["case"] == "B":
        tested = ("registry resolution is tested" if selected["registry_resolution_tested"]
                  else "registry resolution is not tested")
        return (
            "skill declares repository-analysis capabilities; "
            f"{tested}; the skill body is not tested and the analysis itself was not run"
        )
    return "local declared coding capability is identified and is not executable; external coding agents stay unauthorized"
