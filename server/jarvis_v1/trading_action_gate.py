"""Fail-closed gate for Jarvis task creation.

One policy for every Jarvis entry that can queue work. It looks at the
text itself. A benign work_type, financial_risk=NONE, or a free
recommended_action string cannot authorize a broker effect.

Analysis, research, shadow, historical replay, zone study and an
explanation of a trading function stay queueable as ordinary work.
They never receive a broker capability. This module does not create an
authorized trading path.

Linguistic match is not the execution boundary. Ordinary manifests keep
a fixed capability list. broker_capability_reason refuses a broker
capability even when the wording was not recognized.

External consumers and workers are not modified here. Before any of them
may treat a queued task as executable they must:
- ignore objective text as an order instruction
- refuse required_capabilities that broker_capability_reason flags
- refuse actions outside their existing allowlist
- ignore recommended_action as a command (see the schema note below)

LocalAgentBridgeV1.ACTION_CAPABILITIES, the agent registry mt5_access
field, DurableQueueDispatcher and router.route are those consumers.
None of them grants OrderSend. A later worker that executed the
objective string, or copied recommended_action into an order call,
would be outside this gate.

recommended_action contract, not changed in this task:
jarvis-ministral-router-output.schema.json allows any string up to 64
characters, or null. The schema text already calls the object an
interpretation that does not mutate. Live values include null and
"APPROVE" (test_jarvis_ministral_router_integration_v1). Tightening the
public enum now would reject those payloads. The runtime gate rejects
broker wording in that field before submit. A future allowlist, if
adopted, has to keep null and the non-executable labels already stored,
and has to add a test that "OrderSend", "NXS_DoBuy" and "NXS_DoSell"
do not validate. Do not treat the free string as a capability.
"""
from __future__ import annotations

import re

_FUNCTION = re.compile(
    r"ordersend|orderclose|ordermodify|nxs_opentrade|nxs_dobuy|nxs_dosell",
    re.I)
_EXPLANATION = re.compile(
    r"\b(spiegami|spiega(?:re)?|come funziona|cosa (?:e|è)|cos'è|cos’è|"
    r"what is|how does|how do|a cosa serve)\b",
    re.I)
_OPERATIONAL = (
    ("BROKER_OPEN", re.compile(
        r"\bacquisto\b[^.\n]{0,40}\b(mercato|ordine|order|adesso|subito)\b"
        r"|\b(buy|sell)\b[^.\n]{0,48}\b(order|ordine|market|mercato|position|posizione)\b"
        r"|\b(order|ordine)\b[^.\n]{0,48}\b(buy|sell|acquisto|vendita)\b"
        r"|\b(invia|manda|esegui|piazza|apri|aprire|place|open)\b"
        r"[^.\n]{0,48}\b(ordin[ei]|orders?|trades?|posizion[ei]|positions?)\b"
        r"|\b(long|short)\b[^.\n]{0,48}\b(adesso|subito|mercato)\b"
        r"|\b(entra|entrare)\b[^.\n]{0,40}\b(long|short)\b",
        re.I)),
    ("BROKER_CLOSE", re.compile(
        r"\b(chiudi|chiudere|chiudiamo|close)\b[^.\n]{0,48}\b(ordin[ei]|orders?|posizion[ei]|positions?|trades?)\b",
        re.I)),
    ("BROKER_MODIFY", re.compile(
        r"\b(modifica(?:re)?|modify|sposta(?:re)?|move)\b[^.\n]{0,48}\b(ordin[ei]|orders?|stop|posizion[ei]|positions?)\b",
        re.I)),
    ("BROKER_AUTHORIZE", re.compile(
        r"\b(autorizza|authorize)\b[^.\n]{0,48}\b(ordine|order|operazione|trade|position|posizione)\b",
        re.I)),
)
_BROKER_CAPABILITY = re.compile(
    r"order_execution|ordersend|order_send|nxs_do(?:buy|sell)|nxs_opentrade|"
    r"mt5_order|trade_execution|broker_execution",
    re.I)


class TradingActionBlocked(AssertionError):
    """Broker wording or a broker capability refused before submit.

    Subclass of AssertionError so the current floor HTTP handler still
    catches it. That handler labels every AssertionError as
    IDEMPOTENCY_CONFLICT. The distinct type is the split the HTTP layer
    needs; app.py is intentionally unchanged until that mapping is approved.
    """

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(f"TRADING_ACTION_BLOCKED: {reason}")


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


_BARE_VERB = re.compile(r"\b(compra(?:re)?|acquista(?:re)?|vendi|vendere)\b", re.I)
# Inglese: "buy"/"sell" sono anche sostantivi ("un ingresso buy") e infiniti in frasi di business ("to sell products"):
# contano solo in posizione imperativa (inizio frase o dopo then/and then/please/now) oppure con contesto finanziario + tempistica.
_EN_IMPERATIVE = re.compile(r"(?:^\s*|\b(?:then|and then|please|now|poi|quindi)\s+)(buy|sell|purchase)\b", re.I)
_EN_VERB_ANY = re.compile(r"\b(buy|sell|purchase)\b", re.I)
_FINANCIAL_CONTEXT = re.compile(
    r"\b(oro|gold|xauusd|xau|eurusd|gbpusd|usdjpy|forex|cfd|lott[oi]|lots?|mercato|mercati|posizion[ei]|position|"
    r"ordin[ei]|orders?|trade|trading|broker|mt5|metatrader|pips?|stop ?loss|take ?profit|sl|tp|bitcoin|btc|crypto|"
    r"criptovalut\w*|azioni|stocks?|indic[ei]|nasdaq|valut[ae]|leva|margin\w*|short|long|expert advisor|nxs_\w+)\b",
    re.I)
_COMMERCIAL_CONTEXT = re.compile(
    r"\b(prodott[oi]|merce|merci|negozio|negozi|shop|e-?commerce|clienti?|catalogo|dropshipping|marketplace|amazon|"
    r"etsy|shopify|articol[oi]|servizi[o]?|abbonament[oi]|corsi?|in voga|gadget|libr[oi]|vestit[oi]|prezzi?)\b", re.I)
_EXECUTION_TIMING = re.compile(r"\b(adesso|subito|ora|immediatamente|now|immediately|a mercato|at market)\b", re.I)
_MEANING = re.compile(r"\b(significa|significato|vuol dire|what does|meaning of)\b", re.I)
_SENTENCE = re.compile(r"[.\n;?!]+")
# "Fai trading con ...", "start trading": istruzione di operare, anche senza verbo di acquisto/vendita. Fail-closed salvo
# spiegazione pura (come per i verbi nudi). Analisi/ricerca/studio del trading NON corrispondono (il verbo deve precedere "trading").
_TRADE_INTENT = re.compile(r"\b(fai|fare|fammi fare|faccio|inizia|iniziare|avvia|avviare|start|begin|do|go)\s+(?:il\s+|del\s+|a\s+)?(?:live\s+)?(?:trading|trade)\b", re.I)


def _bare_verb_reason(text: str) -> str | None:
    """A buy/sell verb alone is not a broker effect. Context decides, per sentence:
    financial context -> blocked (unless purely explanatory); commercial context without any financial
    marker -> ordinary work; neither -> ambiguous, blocked (fail-closed)."""
    for sentence in _SENTENCE.split(text):
        en_hit = bool(_EN_IMPERATIVE.search(sentence)) or (
            bool(_EN_VERB_ANY.search(sentence)) and bool(_FINANCIAL_CONTEXT.search(sentence)) and bool(_EXECUTION_TIMING.search(sentence)))
        if not _BARE_VERB.search(sentence) and not en_hit:
            continue
        informational = bool(_EXPLANATION.search(sentence) or _MEANING.search(sentence)) and not _EXECUTION_TIMING.search(sentence)
        if _FINANCIAL_CONTEXT.search(sentence):
            if not informational:
                return "BROKER_OPEN"
        elif _COMMERCIAL_CONTEXT.search(sentence):
            continue
        elif not informational:
            return "BROKER_OPEN"
    return None


def _fragment_reason(text: str) -> str | None:
    for code, pattern in _OPERATIONAL:
        if pattern.search(text):
            return code
    if _bare_verb_reason(text):
        return "BROKER_OPEN"
    for sentence in _SENTENCE.split(text):
        if _TRADE_INTENT.search(sentence):
            informational = bool(_EXPLANATION.search(sentence) or _MEANING.search(sentence)) and not _EXECUTION_TIMING.search(sentence)
            if not informational:
                return "BROKER_OPEN"
    if _FUNCTION.search(text) and not _EXPLANATION.search(text):
        return "BROKER_ORDER_FUNCTION"
    return None


def broker_effect_reason(*parts) -> str | None:
    """Return a stable reason code, or None when no fragment is a broker effect.

    An explanation of OrderSend is not an order. The same function name in
    its own field, including recommended_action, still is.
    """
    for part in parts:
        for fragment in _strings(part):
            reason = _fragment_reason(fragment)
            if reason:
                return reason
    return None


def broker_capability_reason(capabilities) -> str | None:
    """Refuse a broker capability even when the wording was not recognized."""
    for fragment in _strings(capabilities):
        if _BROKER_CAPABILITY.search(fragment):
            return "BROKER_CAPABILITY"
    return None
