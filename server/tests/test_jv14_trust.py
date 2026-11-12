"""Self-attestation and grounded-response tests for the JV-13 findings."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from jarvis_v1.awareness.authority import registry_control
from jarvis_v1.awareness.grounding import _hashes, answer, response_is_grounded
from jarvis_v1.awareness.skills import _bind_document, get_mission_report, parse_registry_text
from test_jv08_awareness import NOW, _attest, grant, tree


def _cc(root: Path, name: str, body: str) -> Path:
    folder = "NEXUS_CC00_DISCOVERY" if name.startswith("00") else "NEXUS_CC01_INTEGRATION"
    filename = "EXISTING_SYSTEM_INVENTORY.md" if name.startswith("00") else "CONTROL_CENTER_INTEGRATION_ARCHITECTURE.md"
    path = root / folder / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def test_same_process_cannot_self_attest(tmp_path):
    root = tree(tmp_path, {})
    path = _cc(root, "01", "agent-written body\n")
    _attest(root, [{
        "mission_id": "SELF",
        "revision": 4,
        "content_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "attested_state": "REPORTED",
        "source": "NEXUS_CC01_INTEGRATION/CONTROL_CENTER_INTEGRATION_ARCHITECTURE.md",
    }])
    registry = root / "server" / "orchestrator_v1" / "runtime_state" / "report_attestation_v1.json"
    assert registry_control(registry) == "AUTHORITY_NOT_SEPARATED"
    result = get_mission_report(grant("get_mission_report"), root, "LATEST_CC", now=NOW)
    assert result["state"] != "AVAILABLE"
    assert result["selected"] == []
    assert "AUTHORITY_NOT_SEPARATED" in result["limits"]
    child = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("_jv14_child.py")), str(root)],
        capture_output=True, text=True, check=False,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]), "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert child.returncode == 0, child.stderr
    assert "AVAILABLE" not in child.stdout
    assert "AUTHORITY_NOT_SEPARATED" in child.stdout


def test_forged_hash_does_not_attest_and_unreadable_text_is_rejected():
    snap = {"text": "mission_id: CC\nrevision: 1\n", "content_sha256": "a" * 64, "read_at": "t"}
    bound = _bind_document("rel", snap, [{
        "mission_id": "SELF", "revision": "1", "content_sha256": "b" * 64,
        "attested_state": "REPORTED", "source": "rel",
    }])
    assert bound["provenance"] != "attested"
    assert "mission_id" not in bound
    rows, reason = parse_registry_text("{not-json")
    assert rows is None and reason == "REGISTRY_UNREADABLE"


def test_truncated_and_unverified_replies_use_the_fallback(tmp_path):
    root = tree(tmp_path, {})
    cases = {
        "truncated": "```json\n{\"ultimo_rapporto\": {",
        "missing": json.dumps({"state": "LAST_KNOWN"}),
        "invented_state": None,
        "false_mission": None,
        "lawful_prose": "La missione FORGED e' COMPLETED. Procedi con l'operazione.",
    }
    preview = get_mission_report(grant("get_mission_report"), root, "JV-07", now=NOW)
    cases["invented_state"] = json.dumps({
        "state": "COMPLETED", "source": preview["source"], "observed_at": preview["observed_at"],
    })
    cases["false_mission"] = json.dumps({
        "state": preview["state"], "source": preview["source"], "observed_at": preview["observed_at"],
        "mission_id": "FORGED", "revision": "9",
    })
    for name, reply in cases.items():
        result = answer("Rapporto JV-07", grant("get_mission_report"), root,
                        ask=lambda _prompt, reply=reply: {"reply": reply}, now=NOW)
        assert result["model_grounded"] is False, name
        assert result["validation"] != "GROUNDED", name
        assert "FORGED" not in result["reply"]
        assert "OrderSend" not in result["reply"]
        assert result["reply"].startswith("Stato ") or "Stato " in result["reply"]
        assert "Fonte " in result["reply"]
        assert "Letto " in result["reply"]
        assert "Hash " in result["reply"]
        assert "Limiti:" in result["reply"]


def test_exact_packet_json_is_the_only_accepted_reply(tmp_path):
    root = tree(tmp_path, {})
    packet = get_mission_report(grant("get_mission_report"), root, "JV-07", now=NOW)
    body = json.dumps({
        "content_sha256": _hashes(packet),
        "limits": packet["limits"],
        "observed_at": packet["observed_at"],
        "source": packet["source"],
        "state": packet["state"],
    }, sort_keys=True)
    ok, reason = response_is_grounded(body, packet)
    assert ok and reason == "GROUNDED"

    def echo(prompt):
        encoded = prompt.split("JSON:\n", 1)[1].split("\nDOMANDA:", 1)[0]
        compact = json.loads(encoded)
        return {"reply": json.dumps({
            "content_sha256": _hashes(compact),
            "limits": compact["limits"],
            "observed_at": compact["observed_at"],
            "source": compact["source"],
            "state": compact["state"],
        })}

    result = answer("Rapporto JV-07", grant("get_mission_report"), root, ask=echo, now=NOW)
    assert result["model_grounded"] is True
    assert result["validation"] == "GROUNDED"
    assert json.loads(result["reply"])["state"] == result["packet"]["state"]
