from jarvis_v1.local_harness import aider_command, attempt, need_gb


def test_aider_keeps_the_radar_05_confinement():
    command = aider_command("Fix the bounded packet")
    assert "--no-auto-commits" in command
    assert "--yes-always" not in command
    assert "--auto-commits" not in command
    assert "ollama_chat/ministral-3:3b" in command


def test_low_ram_does_not_call_the_model():
    result = attempt(5.83, "Fix the bounded packet")
    assert result["status"] == "QUEUED_RESOURCE"
    assert result["calls"] == 0
    assert result["need_gb"] == round(need_gb(), 2)
    assert result["opencode"] == "1.19.6"
