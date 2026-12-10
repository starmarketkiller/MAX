"""F08 (VEGETA 24fbb850e7): meno dipendenza dalle euristiche testuali. Il testo resta una barriera secondaria; la prima e'
la capability list. Qui: normalizzazione anti-elusione, chiavi dei dict, contesto finanziario esteso, lingue aggiuntive e
INTENTO STRUTTURATO che puo' solo restringere (mai autorizzare un effetto broker). Nessuna abilitazione al trading."""
import pytest

from jarvis_v1.trading_action_gate import broker_capability_reason, broker_effect_reason, structured_intent_reason


# ---- elusione tramite codifica del testo
@pytest.mark.parametrize("text", [
    "ord​ersend per aprire la posizione",          # zero-width space dentro il nome della funzione
    "n­xs_dobuy adesso",                            # soft hyphen
    "ｓｅｌｌ XAUUSD ｎｏｗ",                              # forma a larghezza intera
    "Ｃｏｍｐｒａ oro adesso",
    "сompra oro adesso",                            # 'c' cirillica
    "vеndi XAUUSD subito a mercato",                # 'e' cirillica
])
def test_obfuscated_broker_wording_is_still_blocked(text):
    assert broker_effect_reason({"objective": text})


def test_normalization_does_not_turn_business_text_into_a_broker_effect():
    assert broker_effect_reason({"objective": "Trova prodotti da vendere nel nostro negozio​ online"}) is None
    assert broker_effect_reason("Ｔrova prodotti da vendere nel negozio") is None


# ---- chiavi dei dict
def test_text_in_dict_keys_is_scanned():
    assert broker_effect_reason({"Compra oro adesso": True})
    assert broker_effect_reason({"ctx": {"ordersend": 1}})
    assert broker_effect_reason([{"Vendi XAUUSD subito a mercato": []}])


# ---- mista commerciale + strumento non elencato
@pytest.mark.parametrize("text", [
    "Compra prodotti e anche EUR/USD",
    "Vendi servizi, poi vendi GBP/JPY",
    "Compra libri e ethereum",
    "Vendi merce e futures sul DAX",
    "Acquista prodotti e anche un ETF",
    "Compra prodotti e SP500",
    "Compra prodotti e petrolio WTI",
])
def test_mixed_commercial_and_financial_instrument_is_blocked(text):
    assert broker_effect_reason({"objective": text})


@pytest.mark.parametrize("text", [
    "Trova prodotti da vendere nel nostro negozio online",
    "Come vendere meglio i nostri articoli su Amazon?",
    "Vendi prodotti con olio d'oliva sul sito",
    "We need to sell products in the new shop",
])
def test_pure_business_text_remains_ordinary_work(text):
    assert broker_effect_reason({"objective": text}) is None


# ---- altre lingue: i verbi nudi seguono le stesse regole di contesto
@pytest.mark.parametrize("text", ["Comprar XAUUSD ahora", "Vender oro ahora", "Achète de l'or maintenant à marché trading",
                                  "Kaufe Gold jetzt am Markt", "Verkaufe XAUUSD sofort"])
def test_other_languages_with_financial_context_are_blocked(text):
    assert broker_effect_reason({"objective": text})


def test_ambiguous_foreign_verb_without_context_fails_closed():
    assert broker_effect_reason({"objective": "Vender ahora"})


# ---- intento strutturato: solo restrizioni
@pytest.mark.parametrize("intent", ["TRADING_ACTION", "broker", {"kind": "ORDER"}, {"domain": "LIVE_TRADING"},
                                    ["BUSINESS", "TRADING_ACTION"], {"kinds": ["ANALYSIS", "BROKER_OPEN"]}])
def test_structured_broker_intent_blocks_even_with_innocuous_text(intent):
    assert broker_effect_reason({"objective": "Riordina le note del progetto", "action_intent": intent}) == "BROKER_STRUCTURED_INTENT"
    assert broker_effect_reason({"objective": "ok", "trading_intent": intent}) == "BROKER_STRUCTURED_INTENT"


def test_unrecognized_structured_intent_fails_closed():
    assert broker_effect_reason({"objective": "ok", "action_intent": "FAI_QUALCOSA"}) == "INTENT_UNRECOGNIZED"
    assert broker_effect_reason({"objective": "ok", "action_intent": {"kind": ""}}) == "INTENT_UNRECOGNIZED"
    assert broker_effect_reason({"objective": "ok", "action_intent": 42}) == "INTENT_UNRECOGNIZED"


@pytest.mark.parametrize("flag", ["broker_effect", "places_order", "requires_broker", "live_trading"])
def test_structured_broker_flags_block(flag):
    assert broker_effect_reason({"objective": "ok", "action_intent": {"kind": "ANALYSIS", flag: True}}) == "BROKER_STRUCTURED_INTENT"
    assert broker_effect_reason({"objective": "ok", "action_intent": {"kind": "ANALYSIS", flag: False}}) is None


@pytest.mark.parametrize("kind", ["BUSINESS", "INFORMATIONAL", "ANALYSIS", "RESEARCH", "SHADOW", "REPLAY"])
def test_declared_benign_intent_never_authorizes_a_broker_effect(kind):
    assert broker_effect_reason({"objective": "Compra oro adesso", "action_intent": kind})        # il testo vince
    assert broker_effect_reason({"objective": "ok", "action_intent": kind, "x": "ordersend"})
    assert broker_effect_reason({"objective": "Riordina le note", "action_intent": kind}) is None  # nessun falso positivo


def test_structured_intent_found_in_nested_manifests_and_lists():
    assert broker_effect_reason("testo", [{"manifest": {"action_intent": "BROKER"}}]) == "BROKER_STRUCTURED_INTENT"
    assert structured_intent_reason([{"a": {"b": {"trading_intent": "ORDER"}}}]) == "BROKER_STRUCTURED_INTENT"
    assert structured_intent_reason({"objective": "x"}) is None
    assert structured_intent_reason("action_intent: BROKER") is None            # solo campi strutturati, non testo libero


def test_generic_intent_key_is_not_reinterpreted():
    # chiavi generiche gia' in uso (es. etichette del router) non vengono bloccate dal nuovo contratto
    assert broker_effect_reason({"objective": "ok", "intent": "TASK_CREATE"}) is None


# ---- capability: invarianti preesistenti e normalizzazione
def test_capability_gate_is_normalized_too():
    assert broker_capability_reason(["order​_execution"]) == "BROKER_CAPABILITY"
    assert broker_capability_reason({"ｍt5_order": True}) == "BROKER_CAPABILITY"
    assert broker_capability_reason(["read_files"]) is None


def test_existing_reason_codes_are_unchanged():
    assert broker_effect_reason("Compra oro adesso") == "BROKER_OPEN"
    assert broker_effect_reason("Chiudi la posizione aperta") == "BROKER_CLOSE"
    assert broker_effect_reason("Spiegami come funziona OrderSend") is None
