from pathlib import Path
from test_desktop_contract_wf06 import graph
from jarvis_v1.desktop_capability import exposed_bodies, PLAN_BODY
from jarvis_v1.desktop_executor_contract import load_manifest

ROOT = Path(__file__).resolve().parents[2]

def test_real_manifest():
    rows = load_manifest(ROOT / "contracts/desktop_capabilities_v1.json")
    assert {r["id"] for r in rows} == {"freefall", "parachuting", "openultron"}
    assert len(rows) == 3

def test_real_graph():
    providers = [p for p in graph(ROOT)["providers"] if p["kind"] == "desktop_executor"]
    assert len(providers) == 3
    for p in providers:
        assert p["execution_authorized"] is False
        assert p["evidence"]["available"] is False
        assert p["permissions"]["tools"] == []
        assert p["permissions"]["terminal_access"] is False
        assert p["permissions"]["mt5_access"] is False

def test_allowlist_unchanged():
    assert exposed_bodies() == {PLAN_BODY}
