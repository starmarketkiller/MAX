"""Classify reuse before writing a new component. One function, no second engine."""
from __future__ import annotations


def classify(*, present: bool, compatible: bool, license_ok: bool, safe: bool,
             resources_ok: bool, gap: str) -> str:
    if not license_ok or not safe or not resources_ok:
        return "REJECT"
    if present and compatible and gap == "":
        return "REUSE"
    if present and compatible and gap == "extend":
        return "EXTEND"
    if compatible and gap == "adapter":
        return "ADAPT"
    return "BUILD"


def recorded() -> dict:
    """Decisions from sources already on disk and from the checks in this session.

    Aider stays REJECT: ADL02B_OPEN_SOURCE_MATRIX says it writes files, auto-commits
    and can run shell, and the old virtualenv has no pyvenv.cfg.
    AirLLM stays REJECT on this host: Intel HD 620, no CUDA, 1 GB shared graphics.
    """
    return {
        "aider": classify(present=False, compatible=True, license_ok=True, safe=False,
                          resources_ok=False, gap="adapter"),
        "airllm": classify(present=False, compatible=False, license_ok=True, safe=True,
                           resources_ok=False, gap="adapter"),
        "ollama": classify(present=True, compatible=True, license_ok=True, safe=True,
                           resources_ok=True, gap=""),
        "mcp_authorized_read": classify(present=True, compatible=True, license_ok=True,
                                        safe=True, resources_ok=True, gap=""),
        "free_coding_worker": classify(present=True, compatible=True, license_ok=True,
                                       safe=True, resources_ok=True, gap=""),
        "vembit": classify(present=False, compatible=False, license_ok=False, safe=False,
                           resources_ok=False, gap=""),
    }
