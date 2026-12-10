"""VEGETA 26140134cf: la telemetria non perde aggiornamenti con piu' istanze/processi sullo stesso file."""
import json
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "server"))

from funding_v1.revenue_automation import RevenueTelemetry  # noqa: E402


def test_two_instances_on_the_same_file_do_not_lose_updates(tmp_path):
    path = tmp_path / "tel.json"
    a, b = RevenueTelemetry(path), RevenueTelemetry(path)    # lock in-process distinti: simulano due worker
    N = 60

    def run(t, prefix):
        for i in range(N):
            t.record_jarvis_event("%s-%d" % (prefix, i), human_decision=True)
    ths = [threading.Thread(target=run, args=(a, "a")), threading.Thread(target=run, args=(b, "b"))]
    [t.start() for t in ths]; [t.join() for t in ths]
    state = json.loads(path.read_text(encoding="utf-8"))
    assert state["jarvis_events_emitted"] == 2 * N, state["jarvis_events_emitted"]
    assert state["human_decisions_requested"] == 2 * N


CHILD = r'''
import sys
sys.path.insert(0, sys.argv[1])
from funding_v1.revenue_automation import RevenueTelemetry
t = RevenueTelemetry(sys.argv[2])
for i in range(40):
    t.record_jarvis_event(sys.argv[3] + str(i))
'''


def test_two_processes_do_not_lose_updates(tmp_path):
    path = tmp_path / "tel.json"
    RevenueTelemetry(path)
    ps = [subprocess.Popen([sys.executable, "-I", "-c", CHILD, str(ROOT / "server"), str(path), p]) for p in ("x", "y", "z")]
    assert [p.wait(timeout=120) for p in ps] == [0, 0, 0]
    assert json.loads(path.read_text(encoding="utf-8"))["jarvis_events_emitted"] == 120


def test_a_corrupt_file_is_an_error_not_a_silent_reset(tmp_path):
    import pytest
    path = tmp_path / "tel.json"
    t = RevenueTelemetry(path)
    t.record_jarvis_event("e1")
    path.write_text("{non json", encoding="utf-8")
    with pytest.raises(Exception):
        t.record_jarvis_event("e2")
    assert path.read_text(encoding="utf-8") == "{non json"      # non sovrascritto con uno stato azzerato
