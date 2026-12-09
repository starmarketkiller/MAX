import json
from pathlib import Path

from jarvis_v1.coding_mission import CodingMission
from jarvis_v1.executor_registry import TECHNOLOGIES, state_of
from jarvis_v1.resource_plan import MIN_FREE_RAM_GB, route_for, select_coding_model
from jarvis_v1.reuse_decision import recorded


def test_coding_model_keeps_the_floor_and_skips_the_small_model():
    plan = select_coding_model(6.07)
    assert plan["floor_gb"] == 4.0
    assert plan["model"] is None
    assert plan["action"] == "queue"
    assert any(item["id"] == "ministral-3:3b" and item["reason"] == "ram" for item in plan["blocked"])
    assert any(item["id"] == "qwen3:0.6b" for item in plan["blocked"])
    fitted = select_coding_model(8.0)
    assert fitted["model"] == "ministral-3:3b"
    assert "qwen3:0.6b" not in (fitted["model"] or "")
    assert route_for(6.07, distinct_roles=True)["route"] == "MULTI_AGENT"
    assert MIN_FREE_RAM_GB == 4.0


def test_reuse_rejects_aider_airllm_and_vembit():
    choices = recorded()
    assert choices["aider"] == "REJECT"
    assert choices["airllm"] == "REJECT"
    assert choices["vembit"] == "REJECT"
    assert choices["ollama"] == "REUSE"
    assert choices["mcp_authorized_read"] == "REUSE"
    assert TECHNOLOGIES["airllm"] == "REJECTED_WITH_EVIDENCE"
    assert TECHNOLOGIES["aider"] == "SOURCE_RECOVERED"
    assert state_of("CLAUDE") == "NOT_QUALIFIED"


def test_coding_mission_writes_a_reviewed_record(tmp_path, monkeypatch):
    # RAM controllata (MASTER-UNIFICATION-01): il test presuppone un host con RAM INSUFFICIENTE per il modello locale
    # (6,07 GB < pavimento 4,0 GB + modello); prima dipendeva dalla RAM reale del momento. Il routing di produzione e' invariato.
    monkeypatch.setattr("jarvis_v1.coding_mission.free_ram_gb", lambda: 6.07)
    result = CodingMission().run(tmp_path / "work", tmp_path / "repo")
    text = (tmp_path / "repo" / "server" / "jarvis_v1" / "technology_status.py").read_text(encoding="utf-8")
    assert result["direct_s"] < result["elapsed_s"]
    assert result["verdict"] == "APPROVE"
    assert result["follow"] is True
    assert result["model_calls"] == 0
    assert result["model_author"] is False
    assert result["knowledge_used"] is True
    assert result["unauthorized"]
    assert "UNAUTHORIZED" in result["unauthorized"]
    assert result["pids"][0] != result["pids"][1]
    assert f'ROUTE = "{result["route"]}"' in text
    assert "MODEL_AUTHOR = False" in text
    assert "qwen3:0.6b" not in text
    assert result["groq"] == "BLOCKED_PRIVATE"
    assert result["review_level"] == "0"
    assert result["inference"] == "DETERMINISTIC"
    assert result["vegeta_autonomous"] is False
    assert result["goku_channel"] == "MANUAL"
    assert result["goku_autonomous"] is False
    assert 'GROQ = "BLOCKED_PRIVATE"' in text
    assert "UNAUTHORIZED_HELD = True" in text
    assert result["next_authorized"] is None
    assert result["plan_rejects"] >= 1
    assert result["plan_rows"] >= result["plan_rejects"]
    metrics = {
        "route": result["route"], "model": result["model"], "inference": result["inference"],
        "groq": result["groq"], "review_level": result["review_level"],
        "free_ram_gb": result["free_ram_gb"],
        "elapsed_s": result["elapsed_s"], "direct_s": result["direct_s"],
        "context_bytes": result["context_bytes"], "model_calls": 0,
        "extra_cost_eur": 0, "f2_closed": False, "reuse": result["reuse"],
        "floor_gb": result["floor_gb"], "vegeta_autonomous": False,
        "goku_channel": "MANUAL",
    }
    Path(r"C:\Users\User\ClaudeWork\NEXUS_AI_DEV_ENGINE_V1\task05_external.json").write_text(
        json.dumps(metrics, indent=2), encoding="utf-8")


def test_coding_mission_routing_with_sufficient_ram_selects_the_local_model(tmp_path, monkeypatch):
    """Condizione opposta: RAM sufficiente -> inferenza LOCAL, livello di revisione 1, modello del piano risorse."""
    monkeypatch.setattr("jarvis_v1.coding_mission.free_ram_gb", lambda: 8.0)
    result = CodingMission().run(tmp_path / "work", tmp_path / "repo")
    assert result["inference"] == "LOCAL" and result["review_level"] == "1"
    assert result["model"] == "ministral-3:3b"
    assert result["groq"] == "BLOCKED_PRIVATE"          # il payload resta privato in entrambe le condizioni
    assert result["model_calls"] == 0 and result["model_author"] is False
