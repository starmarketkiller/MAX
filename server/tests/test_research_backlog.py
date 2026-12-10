from pathlib import Path

from jarvis_v1.research_backlog import (
    RECONCILED, global_reconciliation, load_plan, next_authorized, receipt, reconcile)

ROOT = Path(__file__).resolve().parents[2]


def test_recovered_plan_is_consumed_and_not_authorized():
    text = load_plan(ROOT)
    record = receipt(text)
    assert record["consulted"] is True
    assert record["unauthorized_held"] is True
    assert record["rejected_stack_preserved"] is True
    assert record["implemented_trading"] is False
    assert record["next_authorized"] is None
    assert next_authorized() is None
    assert record["counts"]["REJECT"] >= 1
    assert record["counts"]["REUSE_EXISTING"] >= 1
    assert record["counts"]["rows"] >= record["counts"]["REJECT"]


def test_phase1_register_keeps_trading_held_and_names_the_gaps():
    report = reconcile()
    assert report["sources"] == len(RECONCILED) == 39
    assert report["trading_authorized"] is None
    assert report["inaccessible"] == [
        "titles-absent-v4", "whitepaper", "launcher-v2"]
    assert report["counts"]["IMPLEMENTED_USED"] == 3
    assert report["counts"]["SOURCE_INACCESSIBLE"] == 3
    assert report["counts"]["TO_QUALIFY"] >= 1
    assert "Non avviare trading" in report["unified_plan"]
    assert report["coverage"]["catalog"] == {"F15": 680, "F19": 56}
    assert report["coverage"]["matrix"] == {"F15": 1461, "F19": 132}
    assert "MISSING:545" in report["coverage"]["missing_in_catalog"]["F15"]
    by_id = {row["id"]: row for row in RECONCILED}
    assert by_id["qwen3-0.6b"]["status"] == "REJECTED"
    assert by_id["one-request"]["status"] == "IMPLEMENTED_USED"
    assert by_id["airllm"]["status"] == "TO_QUALIFY"
    assert by_id["pc-opt-02"]["status"] == "BLOCKED"


def test_global_index_does_not_add_catalog_units_to_matrix_rows():
    report = global_reconciliation()
    assert report["additive"] is False
    assert report["catalog_units_unique"] == 2837
    assert report["matrix_rows"] == 5126
    assert report["matrix_families_absent"] == ["F05", "F09"]
    assert report["hypothesis_codes"] == 99
    assert report["hypothesis_rows"] == 132
    assert report["hypotheses_individually_reconciled"] is False
    assert report["laws"] == "MISSING_SOURCE"
    assert report["index_used_in_workflow"] == 0
    assert set(report["departments"]) == set("ABCDEFGHIJKLM")
    assert report["departments"]["D"]["matrix_rows"] == 1461
    assert report["departments"]["A"]["catalog_units"] == 56
    assert report["departments"]["B"]["matrix_rows"] == 0
    assert report["departments"]["E"]["matrix_rows"] == 0
    assert [item["status"] for item in report["implementation_order"][7:12]] == ["BLOCKED"] * 5
