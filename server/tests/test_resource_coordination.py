"""Coordinamento risorse nell'ambiente candidato (MASTER-UNIFICATION-01): sotto lease di una missione pesante NESSUN
componente (worker, Jarvis coding path, stream gateway) ricarica il modello; rollback esplicito via NEXUS_RESOURCE_LEASE_DISABLED."""
from __future__ import annotations

import urllib.request

import pytest

from orchestrator_v1.core import resource_lease


@pytest.fixture
def leased(monkeypatch):
    # I moduli vanno importati PRIMA di sostituire http.client.HTTPConnection: un import a freddo che derivi da quella
    # classe (es. librerie HTTP) fallirebbe con "function() argument 'code' must be code" (passava solo in suite, con i
    # moduli gia' caricati da altri test).
    from jarvis_v1 import augmented_mission, multi_agent_workflow  # noqa: F401
    from jarvis_v1.performance import temp_stream_gateway  # noqa: F401
    monkeypatch.delenv("NEXUS_RESOURCE_LEASE_DISABLED", raising=False)
    monkeypatch.setattr(resource_lease, "model_load_allowed", lambda path=None: (False, "RESOURCE_LEASED_BY_HEAVY_MISSION_PID_1"))

    def boom(*a, **k):
        raise AssertionError("chiamata di rete verso Ollama durante la lease")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    import http.client
    monkeypatch.setattr(http.client, "HTTPConnection", boom)


def test_augmented_mission_does_not_call_ollama_under_lease(leased):
    from jarvis_v1 import augmented_mission
    out = augmented_mission._ask("x", 99.0)
    assert out["called"] is False and out["model_calls"] == 0 and out["reason"].startswith("RESOURCE_LEASED")


def test_multi_agent_workflow_does_not_call_ollama_under_lease(leased):
    from jarvis_v1 import multi_agent_workflow
    out = multi_agent_workflow.classify_once(99.0)
    assert out["called"] is False and out["reason"].startswith("RESOURCE_LEASED")


def test_stream_gateway_yields_nothing_and_records_the_reason_under_lease(leased):
    from jarvis_v1.performance import temp_stream_gateway as tsg
    holder = {}
    assert list(tsg.ollama_chunks("x", stream=False, timeout=1, close_holder=holder)) == []
    assert holder["blocked_by_lease"] is True and holder["reason"].startswith("RESOURCE_LEASED")


def test_ram_floor_still_wins_before_the_lease_check(leased):
    from jarvis_v1 import augmented_mission
    assert augmented_mission._ask("x", 1.0)["reason"] == "ram-floor"   # il gate specifico del modello non e' sostituito


def test_operator_rollback_switch_disables_the_coordination(monkeypatch):
    monkeypatch.setenv("NEXUS_RESOURCE_LEASE_DISABLED", "1")
    assert resource_lease.model_load_allowed() == (True, "LEASE_DISABLED_BY_OPERATOR")


def test_gateway_maps_a_lease_deferral_to_503_not_a_model_failure():
    """Il gateway non deve presentare un rinvio per lease come guasto del modello (502): e' un 503 riprovabile."""
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("nxs_gateway_under_test", root / "LocalBridge" / "nexus_local_inference_gateway.py")
    gw = importlib.util.module_from_spec(spec); spec.loader.exec_module(gw)
    leased = gw._model_failure({"error": "RESOURCE_LEASED_BY_HEAVY_MISSION_PID_123"})
    assert leased["status"] == 503 and leased["ok"] is False
    assert gw._model_failure({"error": "LEASE_UNREADABLE_FAIL_CLOSED"})["status"] == 503
    # invariati: modello assente 409, guasto vero 502
    assert gw._model_failure({"error": "MODEL_NOT_INSTALLED:x"})["status"] == 409
    assert gw._model_failure({"error": "timeout"})["status"] == 502
