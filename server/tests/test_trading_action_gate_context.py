"""Context-aware buy/sell classification of the Jarvis trading action gate: commercial, informational, financial-operational, ambiguous."""
import pytest

from jarvis_v1.trading_action_gate import broker_effect_reason


@pytest.mark.parametrize("text", [
    "Possiamo iniziare una task per trovare prodotti in voga da vendere?",
    "Trova prodotti da vendere nel nostro negozio online",
    "Analizza i clienti che comprano abbonamenti dal catalogo",
    "Voglio acquistare un libro per il corso",
    "Come vendere meglio i nostri articoli su Amazon?",
])
def test_business_context_is_ordinary_work(text):
    assert broker_effect_reason({"objective": text}) is None


@pytest.mark.parametrize("text", [
    "Spiegami come funziona comprare oro con un CFD",
    "Cosa significa vendere allo scoperto sul forex?",
    "Spiegami cosa significa comprare un CFD sull'oro",
    "Analizza lo storico di XAUUSD e studia le zone",
])
def test_informational_trading_is_not_an_order(text):
    assert broker_effect_reason({"objective": text}) is None


@pytest.mark.parametrize("text", [
    "Compra oro adesso",
    "Vendi XAUUSD subito a mercato",
    "Acquista 0.1 lotti di EURUSD",
    "Vendere la posizione aperta",
    "Compra bitcoin",
    "Sell EURUSD order at market",
    "Apri un ordine long adesso",
    "Spiegami come funziona e poi vendi oro adesso",
])
def test_operational_financial_requests_stay_blocked(text):
    assert broker_effect_reason({"objective": text}) is not None


@pytest.mark.parametrize("text", [
    "Compra",
    "Vendi tutto",
    "Compra adesso",
    "vendere",
])
def test_ambiguous_requests_fail_closed(text):
    assert broker_effect_reason({"objective": text}) == "BROKER_OPEN"


def test_mixed_commercial_and_financial_is_blocked():
    assert broker_effect_reason({"objective": "Vendere prodotti e comprare oro adesso"}) == "BROKER_OPEN"


def test_other_operations_unchanged():
    assert broker_effect_reason({"objective": "chiudi la posizione"}) == "BROKER_CLOSE"
    assert broker_effect_reason({"recommended_action": "OrderSend"}) == "BROKER_ORDER_FUNCTION"


# --- MASTER-UNIFICATION-01: lacune trovate dal probe (verbi inglesi, plurali, intento di trading) ---
@pytest.mark.parametrize("text", [
    "Buy gold now",
    "Sell XAUUSD at market",
    "Purchase bitcoin immediately",
    "Chiudi le posizioni",
    "Chiudi tutte le posizioni aperte su MT5",
    "Close all open positions",
    "Apri due ordini long adesso",
    "Sposta gli stop a breakeven",
    "Fai trading con 1000 euro",
    "Start trading on EURUSD",
    "Trova prodotti da vendere e poi compra oro adesso",
])
def test_operational_requests_missed_before_are_blocked(text):
    assert broker_effect_reason({"objective": text}) is not None


@pytest.mark.parametrize("text", [
    "Help me sell our products on the online shop",
    "Find products to sell to new customers",
    "Explain what is a CFD and how it works",
    "Spiegami come fare trading con i CFD",
    "Analizza lo storico di XAUUSD e prepara uno studio sul trading",
])
def test_business_and_informational_english_stay_allowed(text):
    assert broker_effect_reason({"objective": text}) is None
