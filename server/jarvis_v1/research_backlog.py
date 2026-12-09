"""Backlog of one recovered plan. This is not a second queue.

The trading gap analysis is a decision record, not an implementation grant.
Rejected and unauthorized items stay out of TaskQueue.
"""
from __future__ import annotations

from pathlib import Path

SOURCE = "docs/EXTERNAL_TRADING_SYSTEMS_REUSE_GAP_ANALYSIS_V1.md"
UNAUTHORIZED = "Nessuno di questi è autorizzato per l'implementazione da questo documento"
REJECTED_STACK = "DUPLICATE_ORCHESTRATION_STACK"

DECISIONS = (
    "REUSE_EXISTING",
    "REJECT",
    "IMPORT_COMPONENT",
    "EXTEND_EXISTING",
    "ADAPT_PATTERN",
    "BENCHMARK_ONLY",
    "NEEDS_DEEP_AUDIT",
)


def load_plan(root: Path) -> str:
    text = (root / SOURCE).read_text(encoding="utf-8")
    if UNAUTHORIZED not in text or REJECTED_STACK not in text:
        raise ValueError("plan not consumed")
    return text


def summarize(text: str) -> dict:
    counts = {name: text.count(f"**{name}**") for name in DECISIONS}
    counts["rows"] = sum(counts.values())
    if counts["rows"] < 1 or counts["REJECT"] < 1 or counts["REUSE_EXISTING"] < 1:
        raise ValueError("plan decisions missing")
    return counts


def next_authorized() -> None:
    """No trading item in this plan is authorized. Nothing is released to run."""
    return None


def receipt(text: str) -> dict:
    counts = summarize(text)
    return {
        "source": SOURCE,
        "consulted": True,
        "unauthorized_held": True,
        "rejected_stack_preserved": REJECTED_STACK in text,
        "next_authorized": next_authorized(),
        "counts": counts,
        "implemented_trading": False,
    }
