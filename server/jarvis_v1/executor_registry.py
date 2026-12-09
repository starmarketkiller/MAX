"""Executor states. A binary on disk is not an invocation."""
from __future__ import annotations

NOT_QUALIFIED = "NOT_QUALIFIED"
VALIDATED = "VALIDATED"

# No live probe is recorded here. Online agents stay unqualified.
STATIC = {
    "deterministic_worker.check_file_hash": {"provider": "local", "invocation": "in-process"},
    "CLAUDE": {"provider": "anthropic", "invocation": "api-key-absent"},
    "CURSOR": {"provider": "cursor", "invocation": "real-cli-refused-by-existing-adapter"},
    "CODEX": {"provider": "openai", "invocation": "binary-present-not-invoked",
              "path": r"C:\Users\User\.codex\.sandbox-bin\codex.exe", "version": "0.160.1"},
    "OLLAMA": {"provider": "local", "invocation": "not-called"},
    "GROQ": {"provider": "groqcloud", "invocation": "key-absent-priced-models"},
    "GROK": {"provider": "xai", "invocation": "api-key-absent"},
    "VEGETA": {"provider": "external", "invocation": "manual-handoff"},
    "GOKU": {"provider": "external", "invocation": "manual-no-public-issue"},
}


# Research-to-implementation. A studied or installed tool is not a completed one.
TECHNOLOGIES = {
    "aider": "SOURCE_RECOVERED",
    "airllm": "REJECTED_WITH_EVIDENCE",
    "ollama": "QUALIFIED",
    "mcp_authorized_read": "USED_IN_REAL_WORKFLOW",
    "free_coding_worker": "USED_IN_REAL_WORKFLOW",
    "vembit": "REJECTED_WITH_EVIDENCE",
    "groqcloud": "REJECTED_WITH_EVIDENCE",
    "grok": "RESEARCHED",
    "vegeta": "TESTED",
    "goku": "SOURCE_RECOVERED",
    "external_trading_gap_analysis": "EVALUATED",
}


def state_of(executor_id: str, *, invoked: bool = False, succeeded: bool = False) -> str:
    if executor_id not in STATIC:
        return NOT_QUALIFIED
    if not invoked:
        return NOT_QUALIFIED
    if succeeded and executor_id == "deterministic_worker.check_file_hash":
        return VALIDATED
    return NOT_QUALIFIED
