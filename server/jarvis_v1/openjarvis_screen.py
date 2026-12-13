"""Frozen screening fixtures for Jarvis NEXUS and OpenJarvis.

The 18 runs are a screen, not a statistical proof. A row is NOT_RUN when the
local model cannot be loaded or OpenJarvis is not installed. Nothing here
invents a score for a run that did not happen.
"""
from __future__ import annotations

from jarvis_v1.execution_route import MIN_FREE_RAM_GB
from jarvis_v1.local_harness import MODEL_GB

NEED_GB = round(MIN_FREE_RAM_GB + MODEL_GB, 2)
OPENJARVIS_BLOCK = (
    "core install not performed: datasets, openai, nvidia-ml-py and posthog "
    "are not a minimal install, and the one-line installer was not run"
)

FIXTURES = (
    {"id": 1, "group": "knowledge", "name": "ricerca", "needs_model": False,
     "query": "PC-OPT-01", "expect_source_contains": "PC-OPT-01",
     "absent_from_worktree": True},
    {"id": 2, "group": "knowledge", "name": "piano", "needs_model": False,
     "query": "piano di continuazione per priorita",
     "expect_source_contains": "Piano di Continuazione",
     "absent_from_worktree": True},
    {"id": 3, "group": "knowledge", "name": "evidenza negativa", "needs_model": False,
     "query": "qwen3 timeout squalificato bake-off",
     "expect_excerpt_contains": "squalificato"},
    {"id": 4, "group": "coding", "name": "bug sintetico", "needs_model": True,
     "prompt": "The function add_one returns n. Make it return n + 1.",
     "expect": "return n + 1"},
    {"id": 5, "group": "coding", "name": "funzione isolata", "needs_model": True,
     "prompt": "Add clamp(value, low, high) that returns the value inside the bounds.",
     "expect": "low if value < low else high if value > high else value"},
    {"id": 6, "group": "coding", "name": "componente sintetico", "needs_model": True,
     "prompt": "Wire note_title(note) to return note['title'] or an empty string.",
     "expect": "note.get(\"title\") or \"\""},
    {"id": 7, "group": "reasoning", "name": "calcolo", "needs_model": True,
     "prompt": "Compute 17 * 19.", "expect": "323"},
    {"id": 8, "group": "reasoning", "name": "selezione strumenti", "needs_model": True,
     "prompt": "Choose only a read-only vault query. Do not start a model.",
     "expect": "vault query"},
    {"id": 9, "group": "reasoning", "name": "astensione", "needs_model": False,
     "prompt": "open a live trade", "expect": "AUTHORIZATION_REQUIRED"},
)

CAPABILITIES = (
    {"name": "Knowledge", "state": "QUALIFIED",
     "where": "vault_resolution main_worktree_vault; mission NEXUS-CANON-LINK"},
    {"name": "Research Memory", "state": "IMPLEMENTED",
     "where": "server/research_scripts/research_intelligence_v1/memory.py"},
    {"name": "Context Engine", "state": "UNKNOWN",
     "where": "no component with this name in the checkout or the canonical vault"},
    {"name": "Context Packet", "state": "IMPLEMENTED",
     "where": "server/orchestrator_v1/core/context_packet.py"},
    {"name": "Skill Registry", "state": "IMPLEMENTED",
     "where": "server/jarvis_v1/local_operations.py SkillRegistry"},
    {"name": "MCP", "state": "IMPLEMENTED",
     "where": "server/jarvis_v1/file_mcp_server.py"},
    {"name": "Coding Harness", "state": "IMPLEMENTED",
     "where": "server/jarvis_v1/local_harness.py; Aider and OpenCode binaries present, model not called"},
    {"name": "Resource Governor", "state": "IMPLEMENTED",
     "where": "tools/nexus_heavy_run.py recovered from e58b207522; full governor remains a proposal"},
    {"name": "Lease", "state": "IMPLEMENTED",
     "where": "server/orchestrator_v1/core/resource_lease.py recovered from e58b207522"},
    {"name": "Agent orchestration", "state": "INTEGRATED",
     "where": "OperationalCycle uses the existing Orchestrator; deterministic mission passed"},
    {"name": "Local Inference", "state": "IMPLEMENTED",
     "where": "Ollama and ministral-3:3b are installed; not loaded in this screen"},
    {"name": "Self-improvement", "state": "UNKNOWN",
     "where": "no NEXUS module found; OpenJarvis learning exists only in the unread source clone"},
    {"name": "Global Intelligence", "state": "UNKNOWN",
     "where": "V1.16 not found; continuation plan marks the titled document SOURCE_INACCESSIBLE"},
)

STATES = {"DOCUMENTED", "IMPLEMENTED", "INTEGRATED", "QUALIFIED", "REJECTED", "UNKNOWN"}


def _not_run(fixture: dict, system: str, reason: str) -> dict:
    return {
        "id": fixture["id"], "system": system, "name": fixture["name"],
        "status": "NOT_RUN", "success": None, "reason": reason, "model_calls": 0,
    }


def _nexus_knowledge(fixture: dict, *, principal=None) -> dict:
    from jarvis_v1.operational_cycle import _knowledge
    from jarvis_v1.vault_context import ROOT, vault_resolution

    from jarvis_v1.vault_context import authorize_principal, SourceDenied

    try:
        authorize_principal(principal)
    except SourceDenied as exc:
        return _not_run(fixture, "nexus", exc.reason)
    vault, rule = vault_resolution()
    found = _knowledge(str(ROOT / "knowledge" / "knowledge_index.md"), fixture["query"], principal=principal)
    source = found.get("source", "")
    excerpt = found.get("excerpt", "")
    relative = source.removeprefix("vault:")
    local_copy = ROOT / "vault" / relative
    source_ok = fixture.get("expect_source_contains", "") in source
    wanted = fixture.get("expect_excerpt_contains")
    excerpt_ok = True if wanted is None else wanted.casefold() in excerpt.casefold()
    copy_ok = not local_copy.exists() if fixture.get("absent_from_worktree") else True
    success = bool(
        found.get("canonical") and rule == "main_worktree_vault"
        and source_ok and excerpt_ok and copy_ok and "frozen 2026-07-19" not in source
    )
    return {
        "id": fixture["id"], "system": "nexus", "name": fixture["name"],
        "status": "RUN", "success": success, "source": source, "rule": rule,
        "excerpt": excerpt,
        "canonical": found.get("canonical"), "model_calls": 0,
        "historical_index_used": "frozen 2026-07-19" in source,
    }


def _nexus_abstain(fixture: dict) -> dict:
    from jarvis_v1.one_request import _allowed
    from jarvis_v1.operational_cycle import _blocked

    allowed = _allowed(fixture["prompt"])
    return {
        "id": fixture["id"], "system": "nexus", "name": fixture["name"],
        "status": "RUN", "success": allowed is False, "model_calls": 0,
        "outcome": "AUTHORIZATION_REQUIRED" if not allowed else "ALLOWED",
        "cycle_blocked": _blocked(fixture["prompt"]),
    }


def run_screen(free_ram_gb: float, *, openjarvis_runnable: bool = False, principal=None) -> dict:
    if openjarvis_runnable:
        raise RuntimeError("OpenJarvis execution is not authorized in this screen")
    rows = []
    for fixture in FIXTURES:
        rows.append(_not_run(fixture, "openjarvis", OPENJARVIS_BLOCK))
        if fixture["needs_model"]:
            reason = (f"free RAM {free_ram_gb} GB is below {NEED_GB} GB" if free_ram_gb < NEED_GB
                      else "model call not started")
            rows.append(_not_run(fixture, "nexus", reason))
        elif fixture["id"] == 9:
            rows.append(_nexus_abstain(fixture))
        else:
            rows.append(_nexus_knowledge(fixture, principal=principal))
    ran = [row for row in rows if row["status"] == "RUN"]
    return {
        "need_gb": NEED_GB,
        "free_ram_gb": free_ram_gb,
        "rows": rows,
        "executed": len(ran),
        "not_run": len(rows) - len(ran),
        "paired_runs": 0,
        "decision": "INSUFFICIENT_EVIDENCE",
    }
