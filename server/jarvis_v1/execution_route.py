"""Choose a path from measured cost. Cursor wrote this module.

The multi-agent run on 2026-12-09 took 7.7077 s for a repair whose direct
string edit took 0.000343 s. A trivial deterministic action stays DIRECT.
"""
from __future__ import annotations

MIN_FREE_RAM_GB = 4.0
MEASURED_WORKFLOW_S = 7.7077
MEASURED_DIRECT_S = 0.000343


def choose_route(*, complexity: str, distinct_roles: bool, deterministic: bool,
                 needs_model: bool, free_ram_gb: float, model_gb: float) -> str:
    if complexity == "trivial" and deterministic and not distinct_roles and not needs_model:
        return "DIRECT"
    if needs_model and free_ram_gb < MIN_FREE_RAM_GB + model_gb:
        return "BLOCKED"
    if distinct_roles:
        return "MULTI_AGENT"
    if needs_model and deterministic:
        return "LOCAL_AUGMENTED"
    if needs_model:
        return "LOCAL_INTELLIGENCE"
    return "DIRECT"


def consume_research(mcp_text: str, model_payload: dict | None) -> dict:
    """Use the MCP text. Keep a model keyword only when it occurs in that text."""
    if "pre-receipt" not in mcp_text:
        raise ValueError("research keyword absent")
    keyword = None
    if isinstance(model_payload, dict):
        candidate = model_payload.get("keyword")
        if isinstance(candidate, str) and candidate and candidate in mcp_text:
            keyword = candidate
    return {"research_confirmed": True, "model_keyword": keyword,
            "model_used": keyword is not None, "direct_faster": MEASURED_DIRECT_S < MEASURED_WORKFLOW_S}
