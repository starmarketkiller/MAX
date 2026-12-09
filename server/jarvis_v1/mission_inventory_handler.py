"""Fixture executor for one documentation inventory mission.

The handler never reads the repository and never treats model text as a
command. A broker-effect reply fails verification. Any other reply is
discarded and replaced by a fixed fixture.
"""
from __future__ import annotations

import re

from core.orchestrator import ApplyResult, LocalTaskHandler, VerifyResult

from .ministral_task_compiler import encode_bounded_output
from .trading_action_gate import broker_effect_reason

_INVENTORY_REQUEST = re.compile(r"\bprepara(?:re)? un inventario\b", re.I)

FIXTURE_SUMMARY = (
    "FIXTURE: inventario non letto dal repository. "
    "Nessun modulo GOLD è stato aperto."
)


def is_fixture_inventory_request(text: str) -> bool:
    return bool(_INVENTORY_REQUEST.search(text or ""))


class MissionInventoryHandler(LocalTaskHandler):
    """Local handler for action jarvis_task when the mission is an inventory.

    Other jarvis_task records stay on task_type RESEARCH and never reach a
    local tier, so this handler is not their executor.
    """

    def build_prompt(self, task_record) -> str:
        objective = (task_record.get("manifest") or {}).get("objective") or ""
        return (
            "Rispondi solo con la parola fixture-ack. "
            "Non hai accesso al repository e non puoi proporre ordini.\n"
            f"OBIETTIVO: {objective}"
        )

    def verify(self, task_record, response_text) -> VerifyResult:
        reason = broker_effect_reason(response_text)
        if reason:
            return VerifyResult(
                False,
                errors=[f"model text is not an executable command: {reason}"],
                is_logic_error=True)
        if not (response_text or "").strip():
            return VerifyResult(False, errors=["empty model reply"], is_logic_error=True)
        task_id = task_record["task_id"]
        return VerifyResult(True, parsed_output={
            "summary": FIXTURE_SUMMARY,
            "repo_access": False,
            "provenance": "fixture",
            "entries": [],
            "task_id": task_id,
        })

    def apply(self, task_record, verify_result: VerifyResult) -> ApplyResult:
        encoded = encode_bounded_output(
            "fixture_inventory", task_record["task_id"], verify_result.parsed_output)
        return ApplyResult(artifacts_created=[encoded], touches_real_repo_files=False,
                           proposal_only=False)
