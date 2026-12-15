"""Gate 02 / Mission G: isolate what the FIRST owner check in ProtectiveState.change contributes (B19).

The second check (right before publishing) already stops a non-owner from changing the state. The first check adds something different and
observable: it makes the owner failure take precedence over every state-dependent error, so a non-owner learns NOTHING about the state
(generation, initialised or not) from the error it gets. These tests assert exactly that, not that the mutant dies by accident."""
import time
from pathlib import Path

import pytest

from jarvis_v1.service import JarvisService  # noqa: F401 - first: puts the `core` package on sys.path
from jarvis_v1 import principal_admission as pa
from jarvis_v1.protective_state import ProtectiveState
from test_research_review_01 import session


def _states(tmp_path):
    state = ProtectiveState(tmp_path / "state.json")
    owner = session(pa.configured_owner_user(), kinds=("research_extraction",))
    intruder = session("somebody-else", kinds=("research_extraction",))
    return state, owner, intruder


def _error_of(state, who, mode, generation):
    with pytest.raises(Exception) as caught:
        state.change(who, mode, generation)
    return type(caught.value).__name__, str(caught.value)


def test_a_non_owner_gets_the_same_error_whatever_the_state_or_the_generation(tmp_path):
    state, owner, intruder = _states(tmp_path)
    uninitialised = [_error_of(state, intruder, "RUN", g) for g in (0, 1, 99)]      # uninitialised state: RUN@0 would be "unknown state"
    state.change(owner, "STOP", 0)
    initialised = [_error_of(state, intruder, "RUN", g) for g in (0, 1, 99)]        # generation 1: only g=1 would be the right one
    assert len(set(uninitialised + initialised)) == 1, (uninitialised, initialised)
    assert not any(word in uninitialised[0][1] for word in ("stale", "unknown", "generation", "initialize"))


def test_the_owner_still_gets_the_state_dependent_errors(tmp_path):
    state, owner, _ = _states(tmp_path)
    assert "unknown state" in _error_of(state, owner, "RUN", 0)[1]
    state.change(owner, "STOP", 0)
    assert "stale" in _error_of(state, owner, "RUN", 99)[1]


def test_a_non_owner_leaves_no_trace_on_disk(tmp_path):
    state, owner, intruder = _states(tmp_path)
    state.change(owner, "STOP", 0)
    before = (state.path.read_bytes(), sorted(p.name for p in tmp_path.iterdir()))
    for g in (0, 1, 99):
        _error_of(state, intruder, "RUN", g)
    assert (state.path.read_bytes(), sorted(p.name for p in tmp_path.iterdir())) == before
