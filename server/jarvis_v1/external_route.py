"""Choose local, GroqCloud, or the deterministic path. GroqCloud is not Grok.

The public model page read on 2026-12-09 lists dollar prices. The Aider page
still names groq/llama3-70b-8192 and calls the access free. That id is not in
the current model list. No call is made, and a priced model is not a fallback.
"""
from __future__ import annotations

import os

from jarvis_v1.resource_plan import route_for

# Empty until an account limits page shows a model at zero cost.
GROQ_FREE_MODELS: tuple[str, ...] = ()
AIDER_GROQ_MODEL = "groq/llama3-70b-8192"
CHANNELS = {"AUTOMATIC", "EVENT", "POLL", "MANUAL"}


def key_present() -> bool:
    return bool(os.environ.get("GROQ_API_KEY"))


def aider_groq() -> dict:
    return {
        "documented_model": AIDER_GROQ_MODEL,
        "on_current_model_list": False,
        "qualified": False,
        "reason": "aider names a model the current Groq list does not publish",
    }


def choose_inference(free_ram_gb: float, *, private_payload: bool,
                     free_models: tuple[str, ...] = GROQ_FREE_MODELS,
                     key_present_flag: bool | None = None) -> dict:
    local = route_for(free_ram_gb, distinct_roles=True)
    present = key_present() if key_present_flag is None else key_present_flag
    if private_payload:
        groq = "BLOCKED_PRIVATE"
    elif not present:
        groq = "BLOCKED_NO_KEY"
    elif not free_models:
        groq = "BLOCKED_PRICED"
    else:
        groq = "GROQ"
    if local["model"]:
        inference = "LOCAL"
    elif groq == "GROQ":
        inference = "GROQ"
    else:
        inference = "DETERMINISTIC"
    return {
        "inference": inference,
        "groq": groq,
        "route": local["route"],
        "model": local["model"],
        "review_level": review_level(inference),
        "aider_groq_qualified": False,
        "floor_gb": local["floor_gb"],
        "blocked": local["blocked"],
    }


def on_quota(status: int) -> str:
    """A 429 waits. It never switches to a priced model."""
    if status == 429:
        return "queue"
    return "stop"


def review_level(inference: str, *, specialist: bool = False) -> str:
    if specialist:
        return "2"
    if inference in {"LOCAL", "GROQ"}:
        return "1"
    return "0"


def packet(*, mission_id: str, attempt_id: str, objective: str, role: str,
           context: str, artifacts: list[str], constraints: list[str],
           acceptance: list[str], dependencies: list[str], deadline: str,
           delivery: str, channel: str) -> dict:
    if channel not in CHANNELS:
        raise ValueError("channel")
    if len(attempt_id) != 32:
        raise ValueError("attempt")
    blob = " ".join([objective, context, delivery, *artifacts, *constraints])
    lowered = blob.lower()
    if "groq_api_key" in lowered or ".env" in lowered or "holdout" in lowered:
        raise ValueError("forbidden context")
    return {
        "mission_id": mission_id,
        "attempt_id": attempt_id,
        "objective": objective,
        "role": role,
        "context": context,
        "artifacts": list(artifacts),
        "constraints": list(constraints),
        "acceptance": list(acceptance),
        "dependencies": list(dependencies),
        "deadline": deadline,
        "delivery": delivery,
        "channel": channel,
        "autonomous": channel == "AUTOMATIC",
    }


def vegeta_transport(attempt_id: str, *, fixture: bool = False) -> dict:
    """Classify the VEGETA link. The manual packet is preparation, not a send."""
    prepared = vegeta_packet(attempt_id)
    if fixture:
        return {
            "kind": "SYNTHETIC_FIXTURE",
            "sent": False,
            "native_transport": False,
            "channel": prepared["channel"],
            "packet": prepared,
        }
    return {
        "kind": "PREPARATION",
        "sent": False,
        "native_transport": False,
        "channel": prepared["channel"],
        "invocation": "manual-handoff",
        "packet": prepared,
    }


def vegeta_packet(attempt_id: str) -> dict:
    """Optional supervisor. The workflow does not wait for a reply."""
    return packet(
        mission_id="NEXUS-EXT-01", attempt_id=attempt_id,
        objective="Review the technology record", role="strategic-supervisor",
        context="handoff only", artifacts=["VEGETA_REVIEW_HANDOFF.md"],
        constraints=["do not approve your own work", "no public issue"],
        acceptance=["findings or an explicit pass"], dependencies=[],
        deadline="2026-12-13", delivery="VEGETA_REVIEW_HANDOFF.md",
        channel="MANUAL")


def goku_packet(attempt_id: str) -> dict:
    """Manual engineering review. A shared GitHub account is not the agent."""
    return packet(
        mission_id="NEXUS-EXT-01", attempt_id=attempt_id,
        objective="Independent security review of the isolated record",
        role="security-reviewer", context="isolated worktree record",
        artifacts=["server/jarvis_v1/technology_status.py"],
        constraints=["do not approve your own work", "no public issue", "no secrets"],
        acceptance=["findings with the same attempt id"], dependencies=[],
        deadline="2026-12-13", delivery="private handoff", channel="MANUAL")
