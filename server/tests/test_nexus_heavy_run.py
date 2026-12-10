import importlib.util
import json
import os
import sys
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("nexus_heavy_run", Path(__file__).resolve().parents[2] / "tools" / "nexus_heavy_run.py")
hr = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(hr)


def test_unknown_measurement_never_admits():
    assert hr.admission(None) == (False, "UNKNOWN_MEASUREMENT")


def test_thresholds_are_the_pc_opt_observer_ones():
    assert hr.admission({"available_mib": 1500, "commit_percent": 91.9})[0] is True
    assert hr.admission({"available_mib": 1499, "commit_percent": 50.0})[0] is False
    assert hr.admission({"available_mib": 9000, "commit_percent": 92.0})[0] is False


def test_lock_is_exclusive_and_owner_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(hr, "LOCK_PATH", tmp_path / "heavy.lock")
    assert hr.acquire("a") == (True, "ACQUIRED")
    ok, why = hr.acquire("b")
    assert ok is False and why.startswith("BUSY_OWNER_a_PID_%d" % os.getpid())
    hr.release()
    assert hr.acquire("c")[0] is True
    hr.release()


def test_dead_owner_is_reported_not_taken_over(tmp_path, monkeypatch):
    lock = tmp_path / "heavy.lock"
    monkeypatch.setattr(hr, "LOCK_PATH", lock)
    lock.write_text(json.dumps({"pid": 2 ** 22 - 3, "owner": "gone"}), encoding="utf-8")
    ok, why = hr.acquire("x")
    assert ok is False and why.startswith("STALE_LOCK_OWNER_GONE")
    assert lock.exists()  # never silently removed: a missing process is not a confirmed stop


def test_refuses_to_start_when_memory_is_short(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(hr, "LOCK_PATH", tmp_path / "heavy.lock")
    monkeypatch.setattr(hr, "measure", lambda: {"available_mib": 100, "commit_percent": 40.0})
    assert hr.main(["--", sys.executable, "-c", "print(1)"]) == 75
    assert "AVAILABLE_100_MIB" in capsys.readouterr().out
    assert not (tmp_path / "heavy.lock").exists()


def test_runs_one_command_and_releases(tmp_path, monkeypatch):
    monkeypatch.setattr(hr, "LOCK_PATH", tmp_path / "heavy.lock")
    monkeypatch.setattr(hr, "measure", lambda: {"available_mib": 8000, "commit_percent": 40.0})
    assert hr.main(["--", sys.executable, "-c", "raise SystemExit(3)"]) == 3
    assert not (tmp_path / "heavy.lock").exists()
