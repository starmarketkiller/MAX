"""Decide whether a future activation may return to the JV-24R gateway.

The function only classifies a command line. It does not stop a process.
"""
from __future__ import annotations

JV24R_MARKER = r"MAX-jv23\LocalBridge\nexus_local_inference_gateway.py"
STREAM_MARKERS = ("temp_stream_gateway", "nexus_stream_gateway")


def rollback_decision(command: str) -> str:
    folded = (command or "").casefold()
    if "ollama" in folded:
        return "refuse_ollama"
    if any(marker in folded for marker in STREAM_MARKERS):
        return "restore_jv24r"
    if JV24R_MARKER.casefold() in folded:
        return "already_jv24r"
    return "refuse_unrecognized"
