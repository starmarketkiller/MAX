"""Candidate streaming reply. Not imported by the live gateway."""
from __future__ import annotations


def wait_text(elapsed_seconds: float) -> str:
    """Visible wait clock. It never claims that a token has arrived."""
    seconds = max(0, int(elapsed_seconds))
    return f"In elaborazione da {seconds} s"


def consume_stream(chunks, *, authorized: bool, clock, on_token):
    """Read an already-authorized model stream to completion.

    A display callback that fails does not stop the remaining chunks.
    An unauthorized call does not pull the iterator, so generation does not start.
    """
    if not authorized:
        return {"ok": False, "error": "UNAUTHORIZED", "text": "", "first_token_s": None,
                "callbacks_failed": 0, "started": False}
    started = False
    parts = []
    first = None
    failed = 0
    for chunk in chunks:
        started = True
        if first is None:
            first = clock()
        parts.append(chunk)
        try:
            on_token(chunk)
        except Exception:  # noqa: BLE001 - the display must not abort generation
            failed += 1
    return {"ok": True, "error": None, "text": "".join(parts), "first_token_s": first,
            "callbacks_failed": failed, "started": started}
