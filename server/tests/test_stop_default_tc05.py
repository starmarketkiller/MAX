"""TC-05 / C - mandatory-STOP default: what the EXISTING protective state does with a missing / unreadable / corrupt state, and that the dispatcher
admission never invents RUN. Qualification of the existing behaviour; no production code is changed and no production state is touched (tmp files only)."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1.service import JarvisService  # noqa: E402,F401 - first: puts the `core` package on sys.path
from jarvis_v1 import dispatch_admission as da  # noqa: E402
from jarvis_v1.protective_state import ProtectiveState  # noqa: E402
from test_bridge_credentials_gate_02 import World  # noqa: E402,F401 (fixture helpers)
from test_recomposition_credential_vault import _owner  # noqa: E402
from test_research_review_01 import session  # noqa: E402


@pytest.fixture
def owner():
    return _owner()


# ---- the state itself ----------------------------------------------------------------------------------------------------------------------
def test_a_missing_state_reads_as_stop_and_is_never_created_by_reading(tmp_path):
    state = ProtectiveState(tmp_path / "stop.json")
    assert state.read() == {"mode": "STOP", "generation": 0} and state.stopped() is True
    assert list(tmp_path.iterdir()) == []


def test_an_unreadable_state_reads_as_stop(tmp_path):
    (tmp_path / "stop.json").mkdir()                              # a directory where the file should be: read_text raises OSError
    assert ProtectiveState(tmp_path / "stop.json").stopped() is True


@pytest.mark.parametrize("text", ["", "null", "[]", "{}", '"RUN"', "RUN", '{"mode":"RUN"}', '{"mode":"RUN","generation":0}',
                                  '{"mode":"RUN","generation":-1}', '{"mode":"RUN","generation":true}', '{"mode":"RUN","generation":"1"}',
                                  '{"mode":"RUN","generation":1.0}', '{"mode":"run","generation":1}', '{"mode":"PAUSE","generation":1}',
                                  '{"mode":"RUN","generation":1,"extra":1}', '{"mode":"RUN","generation":1}garbage', "\x00\x01"])
def test_every_malformed_state_reads_as_stop(tmp_path, text):
    path = tmp_path / "stop.json"
    path.write_text(text, encoding="utf-8")
    assert ProtectiveState(path).stopped() is True


def test_a_valid_run_state_is_the_only_run(tmp_path):
    path = tmp_path / "stop.json"
    path.write_text(json.dumps({"mode": "RUN", "generation": 1}), encoding="utf-8")
    assert ProtectiveState(path).stopped() is False
    path.write_text(json.dumps({"mode": "STOP", "generation": 2}), encoding="utf-8")
    assert ProtectiveState(path).stopped() is True


def test_a_state_corrupted_after_run_falls_back_to_stop(tmp_path, owner):
    state = ProtectiveState(tmp_path / "stop.json")
    state.change(owner, "STOP", 0)
    state.change(owner, "RUN", 1)
    assert state.stopped() is False
    state.path.write_text("{truncated", encoding="utf-8")
    assert state.stopped() is True


# ---- authorised initialisation, never an automatic RUN ------------------------------------------------------------------------------------
def test_run_cannot_be_the_first_state_even_for_the_owner(tmp_path, owner):
    state = ProtectiveState(tmp_path / "stop.json")
    with pytest.raises(PermissionError, match="initialize STOP first"):
        state.change(owner, "RUN", 0)
    assert not state.path.exists()


def test_initialisation_to_stop_needs_an_authenticated_owner_and_leaves_no_trace_otherwise(tmp_path):
    intruder = session("somebody-else", kinds=("vault",))
    state = ProtectiveState(tmp_path / "stop.json")
    with pytest.raises(Exception):
        state.change(intruder, "STOP", 0)
    assert not state.path.exists()


def test_the_documented_procedure_is_owner_stop_then_owner_run_with_the_right_generation(tmp_path, owner):
    state = ProtectiveState(tmp_path / "stop.json")
    assert state.change(owner, "STOP", 0) == {"mode": "STOP", "generation": 1}
    with pytest.raises(PermissionError, match="stale generation"):
        state.change(owner, "RUN", 0)                             # a stale caller cannot resume
    assert state.change(owner, "RUN", 1) == {"mode": "RUN", "generation": 2}


# ---- the dispatcher admission built on it --------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("mode", ["enforce", "off"])
def test_a_configured_but_missing_state_denies_in_both_modes_and_creates_nothing(tmp_path, mode):
    admit = da.build_dispatch_admit(queue=None, mode=mode, state_path=tmp_path / "stop.json", base=(lambda t: True))
    assert admit("T1") is False
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("mode", ["enforce", "off"])
def test_stop_is_independent_of_the_component_switch(tmp_path, owner, mode):
    state = ProtectiveState(tmp_path / "stop.json")
    state.change(owner, "STOP", 0)
    admit = da.build_dispatch_admit(queue=None, mode=mode, state_path=state.path, base=(lambda t: True))
    assert admit("T1") is False
    state.change(owner, "RUN", 1)
    assert admit("T1") is True                                    # the verdict follows the state, not a cached value


def test_off_with_no_state_is_the_documented_no_perimeter_default(monkeypatch):
    monkeypatch.delenv(da.STATE_ENV, raising=False)
    monkeypatch.delenv(da.REQUIRED_ENV, raising=False)
    assert da.build_dispatch_admit(queue=None, mode="off") is None


@pytest.mark.parametrize("mode", ["enforce", "off"])
def test_a_required_state_that_is_not_configured_denies_everything(monkeypatch, mode):
    monkeypatch.delenv(da.STATE_ENV, raising=False)
    monkeypatch.setenv(da.REQUIRED_ENV, "1")
    admit = da.build_dispatch_admit(queue=None, mode=mode, base=(lambda t: True))
    assert callable(admit) and admit("T1") is False


def test_the_state_is_read_on_every_decision_so_a_stop_takes_effect_immediately(tmp_path, owner):
    state = ProtectiveState(tmp_path / "stop.json")
    state.change(owner, "STOP", 0)
    state.change(owner, "RUN", 1)
    admit = da.build_dispatch_admit(queue=None, mode="enforce", state_path=state.path, base=(lambda t: True))
    assert admit("T1") is True
    state.change(owner, "STOP", 2)
    assert admit("T1") is False


# ---- consumer inventory (drift detector) ---------------------------------------------------------------------------------------------------
def _production_files():
    for path in SERVER.rglob("*.py"):
        parts = {x.lower() for x in path.parts}
        if "tests" in parts or "__pycache__" in parts or ".git" in parts or "static" in parts:
            continue
        yield path


def test_the_only_production_constructor_of_the_state_is_the_dispatch_admission():
    pattern = re.compile(r"ProtectiveState\(")
    found = sorted(str(p.relative_to(SERVER)).replace("\\", "/") for p in _production_files()
                   if p.name != "protective_state.py" and pattern.search(p.read_text(encoding="utf-8", errors="ignore")))
    assert found == ["jarvis_v1/dispatch_admission.py"]


def test_no_production_module_writes_the_state_except_the_owner_change_method():
    writers = []
    for path in _production_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        if path.name != "protective_state.py" and re.search(r"\.change\(\s*[^)]*[\"'](RUN|STOP)[\"']", text):
            writers.append(str(path.relative_to(SERVER)).replace("\\", "/"))
    assert writers == []


def test_no_production_module_defaults_to_run():
    offenders = []
    for path in _production_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        if re.search(r"""["']mode["']\s*:\s*["']RUN["']""", text) and path.name != "protective_state.py":
            offenders.append(str(path.relative_to(SERVER)).replace("\\", "/"))
    assert offenders == []
