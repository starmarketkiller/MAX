"""ASGI -> unchanged canonical queue, ledger and delegation store. Not Claude Cloud."""
import json
import os
from pathlib import Path
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jarvis_v1.workforce_access import build_router
from test_workforce_access_cw02 import world, body, writer  # noqa: F401


@pytest.fixture
def client(world):
    app = FastAPI()
    app.include_router(build_router(world.access))
    with TestClient(app) as c:
        trace = os.environ.get("NEXUS_CW02_TRACE")
        if trace:
            def observed(response):
                # Synthetic ASGI traffic only; never headers, bodies or secrets.
                with open(trace, "a", encoding="utf-8") as handle:
                    handle.write(json.dumps({"transport": "IN_PROCESS_ASGI_SYNTHETIC",
                                             "method": response.request.method,
                                             "path": response.request.url.path,
                                             "status": response.status_code}) + "\n")
            c.event_hooks["response"].append(observed)
        yield c


def header(issued):
    return {"Authorization": "Bearer " + issued.secret}


def test_http_read_only_and_writer_separation(client, world):
    w = world
    original = Path(w.q.path).read_bytes()
    assert client.get("/api/workforce/v1/context").status_code == 401
    result = client.get("/api/workforce/v1/context", headers=header(w.reader))
    assert result.status_code == 200 and result.json()["baseline_sha"].startswith("f9766517")
    assert result.headers["Cache-Control"] == "no-store"
    assert client.get("/api/workforce/v1/sources/master", headers=header(w.reader)).json()["text"].startswith("V2.23")
    response = client.put("/api/workforce/v1/tasks/TASK_MISSION_A/checkpoint", headers=header(w.reader), json=body(w))
    assert response.status_code == 403
    assert Path(w.q.path).read_bytes() == original


def test_http_checkpoint_handoff_resume(client, world):
    w = world; a = writer(w)
    url = "/api/workforce/v1/tasks/TASK_MISSION_A/checkpoint"
    first = client.put(url, headers=header(a), json=body(w))
    assert first.status_code == 200
    assert client.put(url, headers=header(a), json=body(w)).json() == first.json()
    assert len(w.ledger.read_all()) == 1
    w.q.release_claim("TASK_MISSION_A", w.q.get("TASK_MISSION_A")["dispatch_claim"]["token"])
    assert client.put(url, headers=header(a), json=body(w)).status_code == 403
    b = writer(w, "vegeta")
    assert client.get("/api/workforce/v1/context", headers=header(b)).json()["tasks"][0]["checkpoint"][0]["digest"] == first.json()["digest"]
    next_body = body(w, 2, first.json()["digest"])
    assert client.put(url, headers=header(b), json=next_body).json()["service_id"] == "vegeta"
    blob = json.dumps(w.ledger.read_all()) + Path(w.q.path).read_text()
    assert a.secret not in blob and b.secret not in blob


@pytest.mark.parametrize("path", ["git/push", "git/merge", "git/branch", "admin", "execute", "claim", "resume", "shell"])
def test_no_git_admin_shell_or_claim_capability(client, world, path):
    response = client.post("/api/workforce/v1/" + path, headers=header(world.reader), json={"command": "git push --no-verify"})
    assert response.status_code in (404, 405)
    assert world.ledger.read_all() == []


def test_host_authority_loss_and_bad_source_do_not_expose_details(client, world):
    w = world
    w.path.write_text("private token=UNPUBLISHED")
    response = client.get("/api/workforce/v1/sources/master", headers=header(w.reader))
    assert response.status_code == 409 and "UNPUBLISHED" not in response.text
    w.ready["value"] = False
    response = client.get("/api/workforce/v1/context", headers=header(w.reader))
    assert response.status_code == 503 and "tasks" not in response.text


def test_http_block_no_automatic_resume(client, world):
    w = world; a = writer(w)
    result = client.post("/api/workforce/v1/tasks/TASK_MISSION_A/block", headers=header(a),
                         json={"reason": "ENDPOINT", "needs": ["endpoint:claude"]})
    assert result.status_code == 200
    for _ in range(3):
        response = client.get("/api/workforce/v1/context", headers=header(w.reader))
        assert response.json()["tasks"][0]["state"] == "BLOCKED"
    assert len(w.ledger.read_all()) == 1
