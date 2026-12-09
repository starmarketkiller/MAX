"""Pick an executable path. The 4 GB floor is not lowered and nothing is killed."""
from __future__ import annotations

from jarvis_v1.execution_route import MIN_FREE_RAM_GB, choose_route

# File sizes from ADL02B_OPEN_SOURCE_MATRIX.md. Not a live model download.
QUALIFIED_CODING = (
    {"id": "ministral-3:3b", "gb": 2.95, "license": "Apache-2.0"},
)
NOT_CODING = {
    "qwen3:0.6b": "removed 2026-12-09; recoverable with ollama pull; not a coding model",
    "qwen2.5:3b-instruct": "kept; Qwen RESEARCH LICENSE excludes productive use; bake-off baseline",
    "gemma3:4b": "Gemma Terms, not tested",
    "qwen3:4b": "removed 2026-12-09; bake-off disqualified; recoverable with ollama pull",
    "qwen2.5:7b-instruct": "removed 2026-12-09; superseded by ministral; recoverable with ollama pull",
}
PROTECTED = ("MetaTester", "Desktop Commander", "MsMpEng", "claude", "Cursor")


def select_coding_model(free_ram_gb: float) -> dict:
    blocked = []
    for name, reason in NOT_CODING.items():
        blocked.append({"id": name, "reason": reason})
    chosen = None
    for candidate in QUALIFIED_CODING:
        need = MIN_FREE_RAM_GB + candidate["gb"]
        if free_ram_gb < need:
            blocked.append({"id": candidate["id"], "reason": "ram", "need_gb": round(need, 2)})
            continue
        chosen = candidate
        break
    return {
        "model": None if chosen is None else chosen["id"],
        "gb": None if chosen is None else chosen["gb"],
        "blocked": blocked,
        "floor_gb": MIN_FREE_RAM_GB,
        "protected": list(PROTECTED),
        "action": "queue" if chosen is None else "available",
    }


def route_for(free_ram_gb: float, *, distinct_roles: bool) -> dict:
    plan = select_coding_model(free_ram_gb)
    route = choose_route(
        complexity="coding",
        distinct_roles=distinct_roles,
        deterministic=plan["model"] is None,
        needs_model=plan["model"] is not None,
        free_ram_gb=free_ram_gb,
        model_gb=plan["gb"] or 0.0,
    )
    return {"route": route, **plan}


def render_status(request: dict) -> str:
    """Deterministic module text. The caller cannot inject statements."""
    route = request["route"]
    if route not in {"DIRECT", "LOCAL_INTELLIGENCE", "LOCAL_AUGMENTED", "MULTI_AGENT", "BLOCKED"}:
        raise ValueError("route")
    attempt = request["attempt_id"]
    if not (isinstance(attempt, str) and len(attempt) == 32 and attempt.isalnum()):
        raise ValueError("attempt")
    nxt = request["next_task_id"]
    if not (isinstance(nxt, str) and nxt.startswith("TASK_") and nxt.isidentifier()):
        raise ValueError("task")
    selected = request["model"] if request["model"] else "none"
    if selected not in {"none", "ministral-3:3b", "qwen2.5:7b-instruct"}:
        raise ValueError("model")
    groq = request["groq"]
    if groq not in {"BLOCKED_PRIVATE", "BLOCKED_NO_KEY", "BLOCKED_PRICED", "GROQ"}:
        raise ValueError("groq")
    level = request["review_level"]
    if level not in {"0", "1", "2", "3"}:
        raise ValueError("review")
    rows = request["plan_rows"]
    rejects = request["plan_rejects"]
    if not (isinstance(rows, int) and isinstance(rejects, int) and 1 <= rejects <= rows <= 200):
        raise ValueError("plan")
    knowledge = request["knowledge_sha256"]
    if not (isinstance(knowledge, str) and len(knowledge) == 64 and all(c in "0123456789abcdef" for c in knowledge)):
        raise ValueError("knowledge")
    lines = [
        '"""Technology states emitted after the claim. Not a model author."""',
        f'ROUTE = "{route}"',
        f'NEXT_TASK = "{nxt}"',
        f'ATTEMPT = "{attempt}"',
        "MODEL_AUTHOR = False",
        f'MODEL_SELECTED = "{selected}"',
        'AIDER = "SOURCE_RECOVERED"',
        'AIRLLM = "REJECTED_WITH_EVIDENCE"',
        'RUNTIME = "ollama"',
        f'GROQ = "{groq}"',
        f'REVIEW_LEVEL = "{level}"',
        'PLAN_SOURCE = "docs/EXTERNAL_TRADING_SYSTEMS_REUSE_GAP_ANALYSIS_V1.md"',
        f'PLAN_ROWS = {rows}',
        f'PLAN_REJECTS = {rejects}',
        'UNAUTHORIZED_HELD = True',
        f'KNOWLEDGE_SHA256 = "{knowledge}"',
        "",
    ]
    return "\n".join(lines)
