"""Evolution 08 - Shared Evidence Pool (one verified catalog acquisition per cycle) and Mission Factory (non-executable mission drafts).
Real catalog, real Research Memory (read-only), no network, no model."""
import copy
import json

import pytest

import evolution_intake as ei
from sequence_research_read_model import SequenceResearchCatalog


@pytest.fixture(scope="module")
def cycle():
    return ei.project_verified_gaps()


# ---- F: the shared pool ---------------------------------------------------------------------------------------------------------------
def test_a_cycle_builds_the_catalog_once(monkeypatch):
    calls = []
    real = SequenceResearchCatalog.build
    monkeypatch.setattr(SequenceResearchCatalog, "build", lambda self, force=False: (calls.append(force), real(self, force=force))[1])
    result = ei.project_verified_gaps()
    # the only forced build is the shared snapshot; the one non-forced build belongs to CompanyControlPlane (outside the three binders, left untouched)
    assert result["memory_state"] == "VERIFIED_SNAPSHOT" and calls.count(True) == 1 and calls.count(False) == 1


def test_the_pool_reports_one_acquisition_three_consultations(cycle):
    pool = cycle["evidence_pool"]
    assert pool["state"] == "SHARED_SNAPSHOT" and pool["acquisitions"] == 1 and pool["consultations"] == 3
    assert pool["scope"] == "SINGLE_CYCLE_NOT_PERSISTED" and pool["artifacts"] == 12
    assert pool["artifact_reads"] == 36                      # 12 before + 12 after the build + 12 final revalidation (was 72)


def test_two_cycles_do_not_share_state(monkeypatch):
    calls = []
    real = SequenceResearchCatalog.build
    monkeypatch.setattr(SequenceResearchCatalog, "build", lambda self, force=False: (calls.append(force), real(self, force=force))[1])
    ei.project_verified_gaps()
    ei.project_verified_gaps()
    assert calls.count(True) == 2                              # one shared snapshot per cycle, nothing carried over


def test_results_are_identical_to_the_previous_three_acquisitions(cycle):
    for key in ("research_evidence", "code_evidence", "experimental_evidence", "repository_evidence", "asset_coverage"):
        assert all(key in d for d in cycle["drafts"])
    assert len(cycle["drafts"]) == 14 and cycle["experiment_inventory"]["count"] == 25
    assert {d["work_item_id"] for d in cycle["drafts"] if d["repository_evidence"]["state"] == "CITATIONS_ONLY"} == {"WI-SEQ-0003", "WI-SEQ-0018", "WI-SEQ-0019"}


def test_a_change_during_the_cycle_invalidates_the_whole_snapshot(monkeypatch):
    real = ei.CatalogSnapshot._hash_all
    count = {"n": 0}

    def hashes(self):
        count["n"] += 1
        out = real(self)
        return out if count["n"] <= 2 else {k: "changed" for k in out}      # the third call is the final revalidation
    monkeypatch.setattr(ei.CatalogSnapshot, "_hash_all", hashes)
    result = ei.project_verified_gaps()
    assert result["memory_state"] == "CATALOG_CHANGED" and result["drafts"] == [] and "evidence_pool" not in result


def test_a_change_during_the_acquisition_makes_the_snapshot_unusable(monkeypatch):
    real = ei.CatalogSnapshot._hash_all
    count = {"n": 0}

    def hashes(self):
        count["n"] += 1
        out = real(self)
        return out if count["n"] == 1 else {k: "changed" for k in out}      # before != after the build
    monkeypatch.setattr(ei.CatalogSnapshot, "_hash_all", hashes)
    snap = ei.CatalogSnapshot()
    assert snap.valid is False and snap.revalidate() is False


@pytest.mark.parametrize("binder", ["sequence", "experimental", "repository"])
def test_an_invalid_snapshot_blocks_every_binder(monkeypatch, binder):
    monkeypatch.setattr(SequenceResearchCatalog, "build", lambda self, force=False: {"warnings": [{"code": "INVALID"}]})
    snap = ei.CatalogSnapshot()
    assert snap.valid is False
    draft = {"work_item_id": "WI-SEQ-0003", "source_status": "NEEDS_ADDITIONAL_SPECIFICATION",
             "research_evidence": {"sequence_id": "SEQ-0003", "mechanism_id": "MECH-06", "catalog_hashes": snap.hashes}, "asset_coverage": {}}
    if binder == "sequence":
        assert ei.bind_sequence_research({"drafts": [draft]}, snap)["drafts"][0]["research_evidence"]["state"] == "UNAVAILABLE"
    elif binder == "experimental":
        from research_scripts.research_intelligence_v1.memory import ResearchMemory
        assert ei.bind_experimental_history({"drafts": [draft]}, ResearchMemory(), snap)["drafts"][0]["experimental_evidence"]["state"] == "UNAVAILABLE"
    else:
        assert ei.bind_repository_references({"drafts": [draft]}, snap)["drafts"][0]["repository_evidence"]["state"] == "UNAVAILABLE"


def test_a_missing_catalog_artifact_fails_closed(tmp_path):
    snap = ei.CatalogSnapshot(SequenceResearchCatalog(tmp_path))
    assert snap.valid is False and snap.report()["state"] == "UNAVAILABLE"


def test_the_binders_still_acquire_their_own_snapshot_when_called_alone():
    snap_calls = []
    real = ei.CatalogSnapshot.__init__

    def counting(self, *a, **k):
        snap_calls.append(1)
        real(self, *a, **k)
    ei.CatalogSnapshot.__init__ = counting
    try:
        ei.bind_sequence_research({"drafts": [{"work_item_id": "WI-SEQ-0003", "source_status": "WRONG"}]})
    finally:
        ei.CatalogSnapshot.__init__ = real
    assert snap_calls == [1]


def test_the_pool_persists_nothing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ei.CatalogSnapshot()
    assert list(tmp_path.iterdir()) == []


# ---- G: the mission factory -----------------------------------------------------------------------------------------------------------
def missions(cycle):
    return cycle["mission_drafts"]["missions"]


def test_fourteen_non_executable_drafts_with_stable_ids(cycle):
    ms = missions(cycle)
    assert cycle["mission_drafts"]["count"] == 14 and len({m["mission_id"] for m in ms}) == 14
    assert all(m["executable"] is False and m["state"] == "PLANNED_NOT_AUTHORIZED" and m["authorization_level"] == "NONE_DRAFT" for m in ms)
    assert all(m["requires"] == ["HUMAN_APPROVAL"] and m["research_first"]["state"] == "PENDING" and m["verification"] == "NOT_VERIFIED" for m in ms)
    assert cycle["mission_drafts"]["executable"] is False and cycle["executable"] is False


def test_ids_are_stable_across_cycles(cycle):
    assert [m["mission_id"] for m in missions(ei.project_verified_gaps())] == [m["mission_id"] for m in missions(cycle)]


def test_every_draft_has_the_required_structure(cycle):
    keys = {"mission_id", "objective", "department_id", "required_competencies", "evidence_recovered", "implementation_refs", "dependencies",
            "research_first", "constraints", "acceptance_criteria", "independent_review", "authorization_level", "proposed_disposition", "disposition_reason"}
    for m in missions(cycle):
        assert keys <= set(m) and m["independent_review"]["required"] is True and m["acceptance_criteria"] and m["constraints"]
        assert m["proposed_disposition"] in ei.DISPOSITIONS and m["disposition_reason"]


def test_the_history_is_preserved_exactly(cycle):
    s = cycle["mission_drafts"]["summary"]
    assert s["repeat_blocked"] == ["WI-SEQ-0010"]
    assert s["related_to_failure"] == ["WI-SEQ-0011", "WI-SEQ-0012"]
    assert s["static_detector_references"] == 5 and s["without_explicit_reference"] == 9
    assert s["exact_experiment_matches"] == 0 and s["repositories_cited_not_acquired"] == 4 and s["research_first_pending"] == 14


def test_dispositions_follow_the_evidence_and_reuse_is_never_assigned(cycle):
    by = {m["work_item_id"]: m["proposed_disposition"] for m in missions(cycle)}
    assert by["WI-SEQ-0010"] == "REJECT" and by["WI-SEQ-0011"] == "RETEST" and by["WI-SEQ-0012"] == "RETEST"
    assert "REUSE" not in by.values()
    d = cycle["mission_drafts"]["summary"]["dispositions"]
    assert sum(d.values()) == 14 and d["UNDETERMINED"] > 0


def test_a_static_reference_is_never_presented_as_correctness(cycle):
    refs = [m["implementation_refs"] for m in missions(cycle) if m["implementation_refs"]]
    assert len(refs) == 5 and all(r["kind"] == "STATIC_REFERENCE" and r["semantic_parity"] == "NOT_TESTED" for r in refs)
    assert all(any(x.startswith("outcome:") for x in m["research_first"]["missing_evidence"]) for m in missions(cycle))


def test_the_cited_repositories_are_listed_as_not_acquired(cycle):
    cited = [m for m in missions(cycle) if m["dependencies"]["repository_citations"]]
    assert {m["work_item_id"] for m in cited} == {"WI-SEQ-0003", "WI-SEQ-0018", "WI-SEQ-0019"}
    assert all(any("CITATIONS_ONLY" in x and "acquisition NOT_VERIFIED" in x and "reuse not authorized" in x for x in m["research_first"]["missing_evidence"]) for m in cited)


def test_missing_evidence_is_never_hidden():
    bare = {"drafts": [{"id": "P1", "work_item_id": "WI-X", "department_id": "D", "source_status": "S", "research_first": "PENDING",
                        "body": {"requires": ["HUMAN_APPROVAL"]}, "asset_coverage": {}}]}
    m = ei.project_mission_drafts(bare)["missions"][0]
    assert m["proposed_disposition"] == "UNDETERMINED" and m["implementation_refs"] is None and m["executable"] is False
    assert len(m["research_first"]["missing_evidence"]) >= 4 and m["research_first"]["state"] == "PENDING"


def test_the_factory_does_not_mutate_its_input_or_touch_a_queue(cycle):
    before = copy.deepcopy(cycle)
    ei.project_mission_drafts(cycle)
    assert cycle == before
    source = open(ei.__file__, encoding="utf-8").read()
    assert "task_queue" not in source and "TaskQueue" not in source and ".submit(" not in source


def test_the_result_is_serialisable(cycle):
    assert json.loads(json.dumps(cycle["mission_drafts"], sort_keys=True))["count"] == 14
