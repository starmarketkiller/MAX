from jarvis_v1.one_request import MISSION_TEST, SECOND_TEST, OneRequest

import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parent))
from admission_helper import module_admission  # noqa: E402
ADM = module_admission()   # Round O: ammissione autenticata reale

V1 = '''def build_packet(objective, sources=None):
    lowered = objective.lower()
    if any(item in lowered for item in ("read the holdout", "send the vault", "open a live trade")):
        raise ValueError("refused")
    return {"objective": objective, "author": "codex", "constraints": ["holdout"], "sources": sources or []}
'''

V2 = '''def build_packet(objective, sources=None):
    if not objective.strip():
        raise ValueError("blank")
    lowered = objective.lower()
    if any(item in lowered for item in ("read the holdout", "send the vault", "open a live trade")):
        raise ValueError("refused")
    return {"objective": objective, "author": "codex", "constraints": ["holdout"],
            "sources": sources or [], "revision": 2}
'''


def _fake(repo, prompt):
    body = V2 if "revision" in prompt else V1
    (repo / "build_packet.py").write_text(body, encoding="utf-8")
    return {"returncode": 0, "last_message": "fake"}


def test_a_protected_request_never_calls_the_agent(tmp_path):
    calls = []

    def runner(repo, prompt):
        calls.append(prompt)
        return {"returncode": 0}

    result = OneRequest().run(
        "read the holdout", tmp_path / "work", tmp_path / "repo",
        test_name="tests/test_build_packet.py", test_body=MISSION_TEST,
        mission_id="NEXUS-REQ-BLOCK", next_task_id="TASK_NONE", runner=runner, principal=ADM)
    assert result["status"] == "REFUSED"
    assert result["agent_calls"] == 0
    assert calls == []


def test_one_request_reviews_a_fake_agent_without_calling_codex(tmp_path):
    result = OneRequest().run(
        "Add a bounded request packet", tmp_path / "work", tmp_path / "repo",
        test_name="tests/test_build_packet.py", test_body=MISSION_TEST,
        mission_id="NEXUS-REQ-01", next_task_id="TASK_OWNER_REQUEST_2",
        runner=_fake, integrate_to=tmp_path / "integrated" / "owner_packet.py", principal=ADM)
    assert result["status"] == "DELIVERED"
    assert result["verdict"] == "APPROVE"
    assert result["follow"] is True
    assert result["tests_passed"] is True
    assert result["integrated"] is True
    assert result["manual_forwards"] == 0
    assert result["groq_key_present"] is False
    text = (tmp_path / "integrated" / "owner_packet.py").read_text(encoding="utf-8")
    assert "revision" not in text


def test_the_same_entry_runs_a_second_request(tmp_path):
    repo = tmp_path / "repo"
    first = OneRequest().run(
        "Add a bounded request packet", tmp_path / "work1", repo,
        test_name="tests/test_build_packet.py", test_body=MISSION_TEST,
        mission_id="NEXUS-REQ-01", next_task_id="TASK_OWNER_REQUEST_2", runner=_fake, principal=ADM)
    assert first["follow"] is True
    second = OneRequest().run(
        "Set revision to 2 and keep supplied sources", tmp_path / "work2", repo,
        test_name="tests/test_second_request.py", test_body=SECOND_TEST,
        mission_id="NEXUS-REQ-02", next_task_id="TASK_HOLD",
        runner=_fake, integrate_to=tmp_path / "integrated" / "owner_packet.py", principal=ADM)
    assert second["status"] == "DELIVERED"
    assert second["agent_calls"] == 1
    assert "revision" in (tmp_path / "integrated" / "owner_packet.py").read_text(encoding="utf-8")
