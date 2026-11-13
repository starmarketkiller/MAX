"""Read a local model stream and close it when the caller cancels.

Closing the socket is the propagation step. It does not, by itself, prove
that Ollama stopped the sampler.
"""
from __future__ import annotations

import json
import time


def pull_until_cancel(readline, is_cancelled, close) -> dict:
    started = None
    pieces = []
    cancelled = False
    while True:
        if is_cancelled():
            started = time.perf_counter()
            close()
            cancelled = True
            break
        line = readline()
        if not line:
            break
        try:
            item = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
            continue
        piece = item.get("response") or ""
        if piece:
            pieces.append(piece)
        if item.get("done"):
            break
    return {
        "text": "".join(pieces),
        "cancelled": cancelled,
        "close_s": None if started is None else round(time.perf_counter() - started, 6),
        "upstream_closed": cancelled,
    }
