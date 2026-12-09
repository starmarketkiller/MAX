"""Executor states. A binary on disk is not an invocation."""
from __future__ import annotations

NOT_QUALIFIED = "NOT_QUALIFIED"
VALIDATED = "VALIDATED"

# No live probe is recorded here. Online agents stay unqualified.
STATIC = {
    "deterministic_worker.check_file_hash": {"provider": "local", "invocation": "in-process"},
    "CLAUDE": {"provider": "anthropic", "invocation": "api-key-absent"},
    "CURSOR": {"provider": "cursor", "invocation": "real-cli-refused-by-existing-adapter"},
    "CODEX": {"provider": "openai", "invocation": "adapter-absent"},
    "OLLAMA": {"provider": "local", "invocation": "not-called"},
}


def state_of(executor_id: str, *, invoked: bool = False, succeeded: bool = False) -> str:
    if executor_id not in STATIC:
        return NOT_QUALIFIED
    if not invoked:
        return NOT_QUALIFIED
    if succeeded and executor_id == "deterministic_worker.check_file_hash":
        return VALIDATED
    return NOT_QUALIFIED
