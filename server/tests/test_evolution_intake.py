import copy
from evolution_intake import project_gaps

def item():
    return {"id":"WI-1","department_id":"QUANT_RESEARCH","normalized_status":"BLOCKED",
            "raw_status":"NEEDS_ADDITIONAL_SPECIFICATION","provenance":{"direct":True}}

def test_blocked_draft_is_not_executable():
    result=project_gaps({"work_items":[item()]})
    draft=result["drafts"][0]
    assert draft["executable"] is False
    assert draft["body"]["requires"] == ["HUMAN_APPROVAL"]
    assert draft["research_first"] == "PENDING"

def test_no_mutation_and_deduplication():
    data={"work_items":[item(),item()]}
    before=copy.deepcopy(data)
    assert len(project_gaps(data)["drafts"]) == 1
    assert data == before

def test_ready_and_missing_id_not_promoted():
    assert not project_gaps({"work_items":[dict(item(),normalized_status="READY"),dict(item(),id=None)]})["drafts"]

def test_stable_id():
    assert project_gaps({"work_items":[item()]}) == project_gaps({"work_items":[item()]})

def test_actual_control_plane():
    from company_control_plane import CompanyControlPlane
    model=CompanyControlPlane().build()
    expected={x["id"] for x in model["work_items"] if x["normalized_status"]=="BLOCKED"}
    result=project_gaps(model)
    assert expected
    assert {x["work_item_id"] for x in result["drafts"]} == expected
    assert all(not x["executable"] for x in result["drafts"])


def test_prior_decision_prevents_duplicate():
    class Memory:
        def current(self, key):
            return {"record_id": key + ".D1", "body": {"status": "REJECTED"}}
    assert not project_gaps({"work_items":[item()]}, Memory())["drafts"]
