"""Operational Integration Gate 01 - EventLedger path handling (found by Codex Agent Bridge Qualification 01, reproduced here).

EventLedger accepted a pathlib.Path but built its lock files with `self.path + ".append"` / `+ ".once"`, so every writer failed with
TypeError. COR-23 had made plain append() depend on that suffix, widening the failure from append_once() to append()."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from orchestrator_v1.core.ledger import EventLedger

SERVER = str(Path(__file__).resolve().parents[1])


def read(path):
    return [x for x in Path(path).read_text(encoding="utf-8").split("\n") if x.strip()]


@pytest.mark.parametrize("kind", ["str", "path", "pathlike"])
def test_append_and_append_once_work_for_every_path_type(tmp_path, kind):
    raw = tmp_path / "l.jsonl"

    class Like:
        def __fspath__(self):
            return str(raw)
    arg = {"str": str(raw), "path": raw, "pathlike": Like()}[kind]
    led = EventLedger(path=arg)
    assert isinstance(led.path, str)                                    # one canonical type from here on
    led.append("TASK_CREATED", "T1", {})
    ev, created = led.append_once("TASK_CREATED", "T2", {}, dedupe_key="k")
    again, created_again = led.append_once("TASK_CREATED", "T2", {}, dedupe_key="k")
    assert created is True and created_again is False and again["event_id"] == ev["event_id"]
    assert len(read(raw)) == 2


def test_default_path_is_still_a_string(monkeypatch, tmp_path):
    import orchestrator_v1.core.ledger as mod
    monkeypatch.setattr(mod, "RUNTIME_STATE_DIR", str(tmp_path))
    assert isinstance(EventLedger().path, str)


def test_a_path_and_a_string_to_the_same_file_share_one_lock(tmp_path):
    """Both spellings must serialize against each other: the lock file name derives from the normalized string."""
    raw = tmp_path / "l.jsonl"
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path\n"
            "from orchestrator_v1.core.ledger import EventLedger\n"
            "led = EventLedger(path=Path(sys.argv[2]))\nfor i in range(25): led.append('TASK_CREATED', 'T_PATH', {'i': i})\n")
    p = subprocess.Popen([sys.executable, "-I", "-c", code, SERVER, str(raw)])
    led = EventLedger(path=str(raw))
    for i in range(25):
        led.append("TASK_CREATED", "T_STR", {"i": i})
    assert p.wait(timeout=120) == 0
    got = read(raw)
    assert len(got) == 50 and len({x for x in got}) == 50                  # no lost, merged or duplicated line across the two spellings
