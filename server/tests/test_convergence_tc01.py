"""TC-01 - the combined candidate (RS-02 + ChatGPT DC01): gateway parity with the Governor, honest network metadata, capability -> admission-class mapping."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
ROOT = SERVER.parent
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1")):
    if p not in sys.path:
        sys.path.insert(0, p)

from jarvis_v1 import desktop_executor_contract as dc  # noqa: E402


def gateway():
    spec = importlib.util.spec_from_file_location("nxs_gateway_tc01", ROOT / "LocalBridge" / "nexus_local_inference_gateway.py")
    gw = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gw)
    return gw


# ---- gateway: a Governor / use-lease denial is a deferral, never a broken model ----------------------------------------
@pytest.mark.parametrize("error", ["RESOURCE_RAM_INSUFFICIENT_3.1GB_NEED_6.95GB", "RESOURCE_RAM_UNMEASURABLE", "RESOURCE_STATE_UNREADABLE_OLLAMA_PS_UNAVAILABLE",
                                   "RESOURCE_MODEL_IN_USE_ministral-3:3b", "RESOURCE_RAM_UNMEASURABLE_ABORT", "RESOURCE_RAM_PRESSURE_ABORT_3.0GB"])
def test_the_gateway_defers_resource_denials_with_503(error):
    out = gateway()._model_failure({"error": error})
    assert out["ok"] is False and out["status"] == 503 and out["error"] == error and "MODEL_CALL_FAILED" not in out["error"]


@pytest.mark.parametrize("error", ["RESOURCE_LEASED_BY_HEAVY_MISSION_PID_1", "LEASE_UNREADABLE_FAIL_CLOSED", "LEASE_OWNER_UNVERIFIABLE_FAIL_CLOSED_PID_9",
                                   "LEASE_LEGACY_PID_ONLY_NOT_AUTHENTICATED_PID_9"])
def test_the_gateway_still_defers_every_lease_denial(error):
    assert gateway()._model_failure({"error": error})["status"] == 503


def test_the_gateway_does_not_hide_a_real_failure_behind_a_deferral():
    gw = gateway()
    assert gw._model_failure({"error": "MODEL_NOT_INSTALLED: x"})["status"] == 409
    for error in ("timeout", "HTTP 500", "RESOURCES_ARE_FINE", None, ""):
        out = gw._model_failure({"error": error})
        assert out["status"] == 502 and out["error"].startswith("MODEL_CALL_FAILED:"), error


def test_the_two_gateway_call_sites_share_one_classification():
    gw = gateway()
    for error in ("RESOURCE_MODEL_IN_USE_m", "RESOURCE_RAM_UNMEASURABLE", "RESOURCE_LEASED_X", "timeout"):
        deferred = gw._lease_deferral(error)
        assert (deferred is not None) == (gw._model_failure({"error": error})["status"] == 503)


# ---- graph metadata: the network flag follows the declaration -------------------------------------------------------------------------------
def graph(root):
    from jarvis_v1 import capability_graph as cg
    return cg.build_capability_graph(root, agent_document={"payload": {"agents": []}}, agent_source="test")


def test_every_acquired_provider_that_declares_network_is_not_reported_as_offline():
    rows = json.loads((ROOT / "contracts" / "desktop_capabilities_v1.json").read_text(encoding="utf-8"))["providers"]
    providers = {p["provider_id"]: p for p in graph(ROOT)["providers"] if p["kind"] == "desktop_executor"}
    assert len(providers) == len(rows) == 3
    for row in rows:
        declared = "provider_network_possible" in row["side_effects"]
        assert providers["desktop:" + row["id"]]["source"]["network"] is declared
    assert any(p["source"]["network"] for p in providers.values())


def test_a_provider_that_declares_no_network_is_reported_offline(tmp_path):
    (tmp_path / "contracts").mkdir()
    (tmp_path / "contracts" / "desktop_capabilities_v1.json").write_text(json.dumps({"providers": [
        {"id": "quiet", "source_repository": "x", "source_commit": "a" * 40, "capabilities": ["desktop_screen_read"], "side_effects": ["screen_capture"]}]}), encoding="utf-8")
    [p] = [p for p in graph(tmp_path)["providers"] if p["kind"] == "desktop_executor"]
    assert p["source"]["network"] is False


# ---- every declared capability falls in a defined admission class, or is refused --------------------------------------------------------------
def declared_capabilities():
    rows = json.loads((ROOT / "contracts" / "desktop_capabilities_v1.json").read_text(encoding="utf-8"))["providers"]
    return sorted({c for r in rows for c in r["capabilities"]})


def test_the_screen_read_is_the_only_read_class():
    assert dc.action_class_for("desktop_screen_read") == dc.ACTION_READ
    assert [c for c in declared_capabilities() if dc.action_class_for(c) == dc.ACTION_READ] == ["desktop_screen_read"]


@pytest.mark.parametrize("capability", ["desktop_visual_guide", "desktop_accessibility", "desktop_input"])
def test_every_effect_capability_needs_the_effect_gate(capability):
    assert dc.action_class_for(capability) == dc.ACTION_INPUT and dc.ACTION_CLASSES[dc.action_class_for(capability)] == "effect"


@pytest.mark.parametrize("capability", ["voice_interface", "desktop_unknown_thing", "", None])
def test_voice_and_unknown_capabilities_have_no_class_and_are_refused(capability):
    assert dc.action_class_for(capability) is None
    request = {"action_class": dc.action_class_for(capability), "target": {"process": "notepad.exe"}, "description": "x"}
    out = dc.authorize_desktop_action(request, admit=lambda kinds: (_ for _ in ()).throw(AssertionError("claim touched")))
    assert out["allowed"] is False and out["reason"] == "DESKTOP_ACTION_CLASS_UNKNOWN"


def test_no_declared_capability_is_silently_unmapped_except_the_voice_interface():
    unmapped = [c for c in declared_capabilities() if dc.action_class_for(c) is None]
    assert unmapped == ["voice_interface"]
