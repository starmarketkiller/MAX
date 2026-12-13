import json
import time
import pytest
from jarvis_v1.service import JarvisService
from jarvis_v1.principal_admission import admit_from_session, AdmissionDenied
from jarvis_v1.authenticated_scope import resolve_authenticated_scope
from core.research_extraction_handler import ResearchExtractionHandler
from test_durable_queue_dispatcher_v1 import manifest

def session(user, state, kinds=("research_extraction",)):
    def decode(_):
        if state.get("revoked"):
            raise ValueError("revoked")
        return {"sub":user,"jti":"fixture-"+user,"exp":time.time()+300}
    return admit_from_session("synthetic",decode,kinds=kinds)

@pytest.fixture
def world(tmp_path):
    svc=JarvisService(str(tmp_path/"q.json"),str(tmp_path/"l.jsonl"))
    task="TASK_RESEARCH_REVIEW"
    lines=["Review before execution."]
    scope=resolve_authenticated_scope("alice")
    svc.orchestrator.register_local_handler("research_extraction",ResearchExtractionHandler())
    svc.orchestrator.submit(manifest(task,created_by=scope.owner,tenant_id=scope.tenant_id),
        action="research_extraction",action_params={"source_lines":lines})
    svc.queue.transition(task,"RUNNING")
    svc.queue.transition(task,"WAITING_PROVIDER")
    svc.orchestrator.accept_local_bridge_result(task,executor="local",response_text=json.dumps(
        {"selections":[{"index":0,"quote":lines[0]}]}),verification={"passed":True},bridge_id="synthetic")
    return svc,task

def test_owner_read_and_detached_projection(world):
    svc,task=world
    p=session("alice",{})
    r=svc.read_research_extraction(task,principal=p)
    assert r["review_state"]=="WAITING_APPROVAL"
    assert r["execution_authorized"] is False
    assert r["independent_review"]=="NOT_ATTESTED"
    r["extraction"]["selections"].clear()
    assert svc.read_research_extraction(task,principal=p)["extraction"]["selections"]
    assert svc.queue.get(task)["state"]=="WAITING_APPROVAL"

@pytest.mark.parametrize("kind",["absent","string","other","wrong_scope","revoked"])
def test_denied(world,kind):
    svc,task=world
    state={}
    p=session("bob" if kind=="other" else "alice",state,("vault",) if kind=="wrong_scope" else ("research_extraction",))
    if kind=="absent": p=None
    if kind=="string": p="alice"
    if kind=="revoked": state["revoked"]=True
    with pytest.raises((PermissionError,AdmissionDenied)):
        svc.read_research_extraction(task,principal=p)

def test_accepted_is_not_executable(world):
    svc,task=world
    svc.queue.decide_accept_only(task,"APPROVE")
    r=svc.read_research_extraction(task,principal=session("alice",{}))
    assert r["review_state"]=="PROPOSAL_ACCEPTED" and not r["execution_authorized"]
    assert svc.queue.claim_next("worker") is None

def test_tampering_refused(world):
    svc,task=world
    data=svc.queue._load()
    data[task]["action_params"]["extraction"]["selections"][0]["quote"]="invented"
    svc.queue._save(data)
    with pytest.raises(AssertionError):
        svc.read_research_extraction(task,principal=session("alice",{}))
