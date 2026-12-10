import pytest

from funding_v1.first_revenue import FirstRevenueStore
from funding_v1.lead_research_cycle import (attach_delivery, book_observed_payment,
                                            open_prospect, public_status)
from orchestrator_v1.core.ledger import EventLedger


def store(tmp_path):
    return FirstRevenueStore(tmp_path / "first_revenue.json",
                             ledger=EventLedger(tmp_path / "ledger.jsonl"))


def items(count=15):
    return [{"display_name": f"Lead {index}", "source_url": f"https://example.com/lead-{index}"}
            for index in range(count)]


def interested(book, lead_id):
    book.record_manual_send(lead_id, approved_fingerprint="fp", draft_fingerprint="fp",
                            approved_by="owner", receipt_reference="gmail-observed")
    book.transition_lead(lead_id, "REPLIED")
    book.transition_lead(lead_id, "INTERESTED")


def test_open_requires_a_public_source_and_does_not_send(tmp_path):
    book = store(tmp_path)
    with pytest.raises(ValueError):
        open_prospect(book, display_name="Ada", company="Ada Web", source_url="ada.example")
    opened = open_prospect(book, display_name="Ada", company="Ada Web",
                           source_url="https://ada.example")
    assert opened["status"] == "CONTACT_READY"
    assert opened["sends_mail"] is False
    again = open_prospect(book, display_name="Ada", company="Ada Web",
                          source_url="https://ada.example")
    assert again["created"] is False and again["lead_id"] == opened["lead_id"]
    assert public_status(book)["moves_money"] is False


def test_delivery_and_payment_stay_closed_until_the_facts_exist(tmp_path):
    book = store(tmp_path)
    opened = open_prospect(book, display_name="Ada", company="Ada Web",
                           source_url="https://ada.example")
    with pytest.raises(ValueError, match="15 to 20"):
        attach_delivery(book, opened["lead_id"], items(14))
    with pytest.raises(ValueError, match="interested"):
        attach_delivery(book, opened["lead_id"], items())
    interested(book, opened["lead_id"])
    with pytest.raises(ValueError, match="unique https"):
        bad = items()
        bad[1]["source_url"] = bad[0]["source_url"]
        attach_delivery(book, opened["lead_id"], bad)
    packed = attach_delivery(book, opened["lead_id"], items())
    assert packed["count"] == 15 and packed["sent"] is False
    with pytest.raises(ValueError, match="Revolut"):
        book_observed_payment(book, lead_id=opened["lead_id"], external_reference="x")
    revenue = book_observed_payment(book, lead_id=opened["lead_id"],
                                    external_reference="revolut-observed-1001", cost=0)
    assert revenue["amount"] == 25 and revenue["gross_margin"] == 25
    assert book.snapshot()["leads"][0]["status"] == "WON"


# --- VEGETA 26140134cf: GET senza effetti di scrittura; provenance dichiarata, non "verificata" -----------------
def test_public_status_is_read_only_on_an_empty_store(tmp_path):
    import json
    book = store(tmp_path)
    before = json.dumps(book.snapshot(), sort_keys=True)
    status = public_status(book)
    assert json.dumps(book.snapshot(), sort_keys=True) == before, "il GET di stato ha scritto nello store"
    assert status["leads"] == [] and status["moves_money"] is False
    ledger = tmp_path / "ledger.jsonl"
    assert not ledger.exists() or ledger.read_text(encoding="utf-8").strip() == ""


def test_owner_typed_facts_are_declared_not_verified(tmp_path):
    book = store(tmp_path)
    opened = open_prospect(book, display_name="Ada", company="Ada Web", source_url="https://ada.example")
    interested(book, opened["lead_id"])
    attach_delivery(book, opened["lead_id"], items())
    book_observed_payment(book, lead_id=opened["lead_id"], external_reference="revolut-observed-1001", cost=0)
    state = book.snapshot()
    confidences = {(state["leads"][0].get("provenance") or {}).get("confidence")}
    confidences |= {(x.get("provenance") or {}).get("confidence") for x in state["payments"]}
    confidences |= {(x.get("provenance") or {}).get("confidence") for x in state.get("revenue", state.get("revenues", []))}
    assert "VERIFIED" not in confidences, "dati digitati dall'owner marcati come verificati dal sistema: %s" % sorted(map(str, confidences))


# --- VEGETA 26140134cf: isolamento dello store ------------------------------------------------------------------
def test_two_stores_on_different_paths_do_not_share_prospects(tmp_path):
    a_dir, b_dir = tmp_path / "a", tmp_path / "b"
    a_dir.mkdir(); b_dir.mkdir()
    a, b = store(a_dir), store(b_dir)
    open_prospect(a, display_name="Ada", company="Ada Web", source_url="https://ada.example")
    assert public_status(a)["leads"] and public_status(b)["leads"] == []
    open_prospect(b, display_name="Bea", company="Bea Web", source_url="https://ada.example")   # stessa fonte, store diverso: nessuna deduplica incrociata
    assert len(public_status(a)["leads"]) == 1 and len(public_status(b)["leads"]) == 1
    assert public_status(a)["leads"][0]["lead_id"] != public_status(b)["leads"][0]["lead_id"]


def test_lead_research_http_mutations_require_authentication_and_the_store_follows_state_dir(monkeypatch):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from fastapi.testclient import TestClient
    import app as nexus_app
    with TestClient(nexus_app.app) as fresh:      # client senza sessione
        for path in ("open", "delivery", "payment"):
            assert fresh.post("/api/revenue/lead-research/" + path, json={}).status_code in (401, 403)
        assert fresh.get("/api/revenue/lead-research/status").status_code == 401
    assert Path(nexus_app.REVENUE_STORE.path).parent == nexus_app._JARVIS_STATE_DIR
