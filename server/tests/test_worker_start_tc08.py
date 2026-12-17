"""TC-08 / M3 - the authenticated worker reports START INTENT before the model call and the OBSERVED run after it.
Real BridgeClient -> signed HTTP request routed in-process to the REAL app endpoint -> real bridge -> real ledger. No network and no model: the model call is a
counter. Three stages stay distinct: PICKED_UP (claim), START_INTENT (before the call), EXECUTION_OBSERVED (after it, worker-asserted evidence, no content).
Not F2 and not a real model run."""
from __future__ import annotations

import hashlib
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

SERVER = Path(__file__).resolve().parents[1]
for p in (str(SERVER), str(SERVER / "tests"), str(SERVER / "orchestrator_v1"), str(SERVER.parent / "LocalBridge")):
    if p not in sys.path:
        sys.path.insert(0, p)

import app as backend  # noqa: E402
import nexus_agent_bridge as client_mod  # noqa: E402
from test_local_agent_bridge_v1 import build, queue_for_bridge, submit  # noqa: E402

SECRET = "s" * 48
TASK = "TASK_BRIDGE"
CODE = json.dumps({"summary": "bounded", "changes": [{"path": "src/sample.py", "content": "VALUE = 2\n"}]})


class Resp:
    def __init__(self, raw):
        self.raw = raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.raw


def opener_for(test_client, log):
    def opener(request, timeout=30):
        path = request.full_url.split("://", 1)[1].split("/", 1)[1]
        log.append(("/" + path, json.loads(request.data or b"{}")))
        r = test_client.post("/" + path, content=request.data, headers={k.lower(): v for k, v in request.header_items()})
        if r.status_code >= 400:
            raise urllib.error.HTTPError(request.full_url, r.status_code, r.text, {}, io.BytesIO(r.content))
        return Resp(r.content)
    return opener


@pytest.fixture
def world(tmp_path, monkeypatch):
    orch, bridge = build(tmp_path)
    submit(orch)
    queue_for_bridge(orch, TASK)
    monkeypatch.setattr(backend, "JARVIS_LOCAL_AGENT_BRIDGE", bridge)
    calls, wire = {"model": 0}, []

    def fake_model(prompt, model=None, **k):
        calls["model"] += 1
        return {"success": True, "model": "ministral", "response_text": CODE}

    monkeypatch.setattr(client_mod.ollama_worker, "call_local_model", fake_model)
    http = TestClient(backend.app)
    cli = client_mod.BridgeClient(base_url="http://localhost:8000", bridge_id="pc-1", secret=SECRET, project_root=tmp_path / "project",
                                  opener=opener_for(http, wire), heartbeat_interval_seconds=3600)
    return orch, bridge, cli, calls, wire


def count(orch, event_type, tool=None):
    return [e for e in orch.ledger.read_all() if e.get("task_id") == TASK and e.get("event_type") == event_type
            and (tool is None or (e.get("payload") or {}).get("tool") == tool)]


OBS = "local_agent_bridge_execution_observed"


def test_three_distinct_stages_in_order_and_the_start_precedes_the_model(world):
    orch, bridge, cli, calls, wire = world
    job = cli.claim()
    assert bridge.execution_stage(TASK) == "PICKED_UP" and count(orch, "TASK_EXECUTION_STARTED") == [] and calls["model"] == 0
    seen = []
    real = client_mod.ollama_worker.call_local_model
    client_mod.ollama_worker.call_local_model = lambda *a, **k: (seen.append((bridge.execution_stage(TASK), len(count(orch, "TASK_EXECUTION_STARTED")))), real(*a, **k))[1]
    try:
        out = cli.execute(job)
    finally:
        client_mod.ollama_worker.call_local_model = real
    assert seen == [("START_INTENT", 1)], "the intent must already be recorded when the model is called"
    assert out["state"] == "WAITING_APPROVAL" and len(count(orch, "TASK_EXECUTION_STARTED")) == 1 and len(count(orch, "TOOL_USED", OBS)) == 1
    stages = [p for p, _ in wire if p.endswith("/start")]
    assert len(stages) == 2, "one intent and one observation"


def test_the_observation_carries_size_and_digest_and_never_the_content(world):
    orch, bridge, cli, calls, wire = world
    cli.execute(cli.claim())
    obs = count(orch, "TOOL_USED", OBS)[0]["payload"]
    assert obs["response_sha256"] == hashlib.sha256(CODE.encode()).hexdigest() and obs["response_bytes"] == len(CODE.encode())
    assert "VALUE = 2" not in json.dumps(count(orch, "TOOL_USED", OBS)) and "response_text" not in json.dumps(obs)


def test_a_refused_start_means_zero_model_calls(world):
    orch, bridge, cli, calls, wire = world
    job = cli.claim()
    bridge.admit = lambda task_id: False                                              # owner STOP / authority withdrawn after the pickup
    assert cli.execute(job) is None
    assert calls["model"] == 0 and count(orch, "TASK_EXECUTION_STARTED") == [] and orch.queue.get(TASK)["state"] == "WAITING_PROVIDER"


def test_an_observation_without_a_prior_intent_is_refused(world):
    orch, bridge, cli, calls, wire = world
    job = cli.claim()
    with pytest.raises(urllib.error.HTTPError) as err:
        cli.report_observed(TASK, job["lease"]["token"], "ministral", "x")
    assert err.value.code == 409 and bridge.execution_stage(TASK) == "PICKED_UP" and count(orch, "TOOL_USED", OBS) == []


def test_a_wrong_token_is_refused_at_both_stages_and_replays_are_idempotent(world):
    orch, bridge, cli, calls, wire = world
    job = cli.claim()
    token = job["lease"]["token"]
    for call in (lambda: cli.report_start(TASK, "not-the-token"), lambda: cli.report_observed(TASK, "not-the-token", "m", "x")):
        with pytest.raises(urllib.error.HTTPError) as err:
            call()
        assert err.value.code == 409
    assert cli.report_start(TASK, token)["first"] is True and cli.report_start(TASK, token)["first"] is False
    assert cli.report_observed(TASK, token, "ministral", "abc")["first"] is True and cli.report_observed(TASK, token, "ministral", "abc")["first"] is False
    with pytest.raises(urllib.error.HTTPError):
        cli.report_observed(TASK, token, "ministral", "DIFFERENT")                       # a second, different observation for the same claim
    assert len(count(orch, "TASK_EXECUTION_STARTED")) == 1 and len(count(orch, "TOOL_USED", OBS)) == 1


@pytest.mark.parametrize("evidence", [None, {}, {"model": "m"}, {"model": "m", "response_sha256": "zz", "response_bytes": 1},
                                      {"model": "m", "response_sha256": "a" * 63, "response_bytes": 1},
                                      {"model": "m", "response_sha256": "z" * 64, "response_bytes": 1},
                                      {"model": "m", "response_sha256": "a" * 64, "response_bytes": -1},
                                      {"model": "m", "response_sha256": "a" * 64, "response_bytes": True},
                                      {"model": "m", "response_sha256": "a" * 64, "response_bytes": 1, "response_text": "leak"}])
def test_malformed_or_content_bearing_evidence_is_refused(world, evidence):
    orch, bridge, cli, calls, wire = world
    job = cli.claim()
    cli.report_start(TASK, job["lease"]["token"])
    with pytest.raises(PermissionError):
        bridge.report_observed(TASK, "pc-1", job["lease"]["token"], evidence)
    assert count(orch, "TOOL_USED", OBS) == []


def test_an_unknown_stage_is_a_400_not_a_start(world):
    orch, bridge, cli, calls, wire = world
    job = cli.claim()
    with pytest.raises(urllib.error.HTTPError) as err:
        cli._request("/api/jarvis/local-bridge/start", {"task_id": TASK, "lease_token": job["lease"]["token"], "stage": "bogus"})
    assert err.value.code == 400 and count(orch, "TASK_EXECUTION_STARTED") == []
