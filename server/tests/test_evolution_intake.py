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


def test_verified_original_memory():
    from evolution_intake import project_verified_gaps
    from research_scripts.research_intelligence_v1.memory import DEFAULT_PATH, sha256_file
    before=sha256_file(DEFAULT_PATH)
    result=project_verified_gaps()
    assert result["memory_state"] == "VERIFIED_SNAPSHOT"
    assert result["memory_records"] > 0
    assert result["memory_sha256"] == before == sha256_file(DEFAULT_PATH)
    assert not result["executable"]

def test_missing_memory(monkeypatch, tmp_path):
    from evolution_intake import project_verified_gaps
    from research_scripts.research_intelligence_v1 import memory
    monkeypatch.setattr(memory,"DEFAULT_PATH",str(tmp_path/"absent.jsonl"))
    assert project_verified_gaps()["memory_state"] == "MISSING"
    assert not list(tmp_path.iterdir())

def test_corrupt_memory(monkeypatch, tmp_path):
    from evolution_intake import project_verified_gaps
    from research_scripts.research_intelligence_v1 import memory
    p=tmp_path/"memory.jsonl"
    p.write_text("invalid json",encoding="utf-8")
    (tmp_path/"memory.checkpoints.jsonl").write_text("",encoding="utf-8")
    monkeypatch.setattr(memory,"DEFAULT_PATH",str(p))
    result=project_verified_gaps()
    assert result["memory_state"] == "UNREADABLE"
    assert result["drafts"] == []


def test_actual_sequence_research_binding():
    from evolution_intake import project_verified_gaps
    result=project_verified_gaps()
    assert len(result["drafts"]) == 14
    for d in result["drafts"]:
        e=d["research_evidence"]
        assert e["state"] == "REFERENCES_BOUND"
        assert e["sequence_id"] == d["work_item_id"][3:]
        assert e["claim_ids"] and e["source_ids"]
        assert e["outcome_tested"] is False
        assert e["validation"] == "NOT_VERIFIED"
        assert d["research_first"] == "PENDING"
        assert not d["executable"]

def test_catalog_warning_blocks_binding(monkeypatch):
    from evolution_intake import bind_sequence_research
    from sequence_research_read_model import SequenceResearchCatalog
    monkeypatch.setattr(SequenceResearchCatalog,"build",lambda self,force=False: {"warnings":[{"code":"INVALID"}]})
    r={"drafts":[{"work_item_id":"WI-SEQ-0003","source_status":"NEEDS_ADDITIONAL_SPECIFICATION"}]}
    assert bind_sequence_research(r)["drafts"][0]["research_evidence"]["state"] == "UNAVAILABLE"

def test_mismatched_status_not_bound():
    from evolution_intake import bind_sequence_research
    r={"drafts":[{"work_item_id":"WI-SEQ-0003","source_status":"WRONG"}]}
    assert bind_sequence_research(r)["drafts"][0]["research_evidence"]["state"] == "UNAVAILABLE"


def test_original_implementation_inventory():
    from evolution_intake import project_verified_gaps
    result=project_verified_gaps()
    i=result["implementation_inventory"]
    assert i["state"] == "HISTORICAL_CENSUS"
    assert i["count"] == len(i["items"]) == 83
    assert len(i["discrepancies"]) == 47
    assert len(i["possible_audit_exclusions"]) == 4
    assert i["current_code_verified"] is False
    assert i["operational"] is None
    assert i["sequence_mapping"] == "NOT_ESTABLISHED"
    assert all(d["asset_coverage"]["nexus_code"] in {"STATIC_REFERENCE_BOUND", "NO_EXPLICIT_REFERENCE", "UNRESOLVED_REFERENCE", "UNAVAILABLE"} for d in result["drafts"])

def test_inventory_warning_fails_closed(monkeypatch):
    from evolution_intake import project_implementation_inventory
    from strategy_census_read_model import StrategyCensusCatalog
    monkeypatch.setattr(StrategyCensusCatalog,"build",lambda self: {"warnings":[{"error":"missing"}]})
    assert project_implementation_inventory()["state"] == "UNAVAILABLE"

def test_inventory_detects_change(monkeypatch):
    from evolution_intake import project_implementation_inventory
    from research_scripts.research_intelligence_v1 import memory
    original=memory.sha256_file
    calls=[]
    def changed(path):
        calls.append(path)
        return original(path) if len(calls)<=3 else "changed"
    monkeypatch.setattr(memory,"sha256_file",changed)
    assert project_implementation_inventory()["state"] == "UNAVAILABLE"


def test_actual_detector_reference_binding():
    from evolution_intake import project_verified_gaps
    result = project_verified_gaps()
    bound = {d["work_item_id"]: d["code_evidence"] for d in result["drafts"]
             if d["code_evidence"]["state"] == "STATIC_REFERENCE_BOUND"}
    assert set(bound) == {"WI-SEQ-0003", "WI-SEQ-0004", "WI-SEQ-0010", "WI-SEQ-0011", "WI-SEQ-0012"}
    assert set(bound["WI-SEQ-0010"]["event_lines"]) == {"SWEEP", "RECLAIM"}
    assert all(e["semantic_parity"] == "NOT_TESTED" and not e["executable"] for e in bound.values())

def test_detector_wrong_mechanism_refused():
    from evolution_intake import bind_detector_references
    d = {"source_status": "NEEDS_ADDITIONAL_SPECIFICATION", "research_evidence":
         {"sequence_id": "SEQ-0003", "mechanism_id": "WRONG"}, "asset_coverage": {}}
    assert bind_detector_references({"drafts":[d]})["drafts"][0]["code_evidence"]["state"] == "UNAVAILABLE"

def test_detector_source_change_refused(monkeypatch):
    from evolution_intake import bind_detector_references
    from research_scripts.research_intelligence_v1 import memory
    monkeypatch.setattr(memory, "sha256_file", lambda path: "changed")
    d = {"source_status": "NEEDS_ADDITIONAL_SPECIFICATION", "research_evidence":
         {"sequence_id": "SEQ-0003", "mechanism_id": "MECH-06"}, "asset_coverage": {}}
    assert bind_detector_references({"drafts":[d]})["drafts"][0]["code_evidence"]["state"] == "UNAVAILABLE"


def test_actual_failure_history_preserved():
    from evolution_intake import project_verified_gaps
    r=project_verified_gaps()
    assert r["experiment_inventory"]["count"] == 25
    d={x["work_item_id"]:x["experimental_evidence"] for x in r["drafts"]}
    assert d["WI-SEQ-0010"]["repeat_blocked"] is True
    assert d["WI-SEQ-0011"]["failure_relation"] == "RELATED_TO_PREVIOUS_FAILURE"
    assert d["WI-SEQ-0012"]["failure_relation"] == "RELATED_TO_PREVIOUS_FAILURE"
    assert all(not e["exact_experiment_refs"] and not e["outcome_validated"] for e in d.values())
    assert any(x["result"]=="NEGATIVE" for x in r["experiment_inventory"]["records"])

def test_experimental_history_refuses_mismatched_hash():
    from evolution_intake import bind_experimental_history
    from research_scripts.research_intelligence_v1.memory import ResearchMemory
    d={"research_evidence":{"sequence_id":"SEQ-0010","mechanism_id":"MECH-19","catalog_hashes":{}},
       "asset_coverage":{}}
    r=bind_experimental_history({"drafts":[d]},ResearchMemory())
    assert r["drafts"][0]["experimental_evidence"]["state"]=="UNAVAILABLE"
    assert r["drafts"][0]["experimental_evidence"]["repeat_blocked"] is None


def test_original_repository_citations_not_acquisition():
    from evolution_intake import project_verified_gaps
    r=project_verified_gaps()
    d=[x for x in r["drafts"] if x["repository_evidence"]["state"]=="CITATIONS_ONLY"]
    assert {x["work_item_id"] for x in d}=={"WI-SEQ-0003","WI-SEQ-0018","WI-SEQ-0019"}
    refs=[a for x in d for a in x["repository_evidence"]["references"]]
    assert len({a["repository"] for a in refs})==4
    assert all(a["acquisition"]=="NOT_VERIFIED" and not a["reuse_authorized"] for a in refs)

def test_repository_binding_refuses_missing_hash():
    from evolution_intake import bind_repository_references
    d={"research_evidence":{"sequence_id":"SEQ-0003","mechanism_id":"MECH-06"},"asset_coverage":{}}
    assert bind_repository_references({"drafts":[d]})["drafts"][0]["repository_evidence"]["state"]=="UNAVAILABLE"
