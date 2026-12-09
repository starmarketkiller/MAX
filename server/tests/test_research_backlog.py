from pathlib import Path

from jarvis_v1.research_backlog import load_plan, next_authorized, receipt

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
