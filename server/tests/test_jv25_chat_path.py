"""JV-25 candidate stream. No Ollama call and no gateway process."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_v1.performance.stream_candidate import consume_stream, wait_text


def test_wait_text_does_not_claim_a_token():
    label = wait_text(4.8)
    assert label == "In elaborazione da 4 s"
    assert "token" not in label.casefold()


def test_unauthorized_stream_does_not_start():
    started = {"value": False}

    def chunks():
        started["value"] = True
        yield "x"

    result = consume_stream(chunks(), authorized=False, clock=lambda: 1, on_token=lambda _chunk: None)
    assert result["ok"] is False
    assert result["error"] == "UNAUTHORIZED"
    assert started["value"] is False


def test_callback_failure_does_not_stop_generation():
    seen = []

    def on_token(chunk):
        seen.append(chunk)
        if chunk == "a":
            raise RuntimeError("display failed")

    result = consume_stream(iter(["a", "b"]), authorized=True, clock=lambda: 0.2, on_token=on_token)
    assert result["text"] == "ab"
    assert result["first_token_s"] == 0.2
    assert result["callbacks_failed"] == 1
    assert seen == ["a", "b"]


def test_first_token_uses_the_first_clock_reading():
    times = iter([1.5, 2.5])
    result = consume_stream(iter(["uno", "due"]), authorized=True, clock=lambda: next(times),
                            on_token=lambda _chunk: None)
    assert result["first_token_s"] == 1.5
    assert result["text"] == "unodue"
