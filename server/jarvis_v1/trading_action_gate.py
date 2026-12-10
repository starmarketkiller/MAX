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

F08 (VEGETA 24fbb850e7) - il testo e' una barriera SECONDARIA. Oltre alla normalizzazione (NFKC, caratteri invisibili,
omoglifi cirillici), alla scansione delle chiavi e al contesto finanziario esteso, un INTENTO STRUTTURATO dichiarato in
`action_intent` o `trading_intent` (stringa, lista o dict con kind/domain/kinds/domains) puo' SOLO restringere:
  * un genere broker (TRADING_ACTION, BROKER, ORDER, ...) o un flag broker (broker_effect, places_order, requires_broker,
    live_trading) blocca anche con testo innocuo (richieste miste incluse);
  * un genere non riconosciuto blocca (fail-closed);
  * un genere benigno dichiarato NON autorizza mai un effetto broker e non rilassa il testo.
Le chiavi generiche (es. `intent`) non sono reinterpretate. Non esiste alcun percorso di autorizzazione: un'autorizzazione
verificabile di un effetto broker non e' una decisione di questo gate.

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
import unicodedata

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


_CONFUSABLES = str.maketrans({
    "\u0430": "a", "\u0435": "e", "\u043e": "o", "\u0440": "p", "\u0441": "c", "\u0443": "y", "\u0445": "x",
    "\u0456": "i", "\u0455": "s", "\u0458": "j", "\u04bb": "h", "\u043a": "k", "\u043c": "m", "\u0442": "t",
    "\u0410": "A", "\u0415": "E", "\u041e": "O", "\u0420": "P", "\u0421": "C", "\u0425": "X", "\u0412": "B",
    "\u041c": "M", "\u041d": "H", "\u041a": "K", "\u0422": "T",
    "\u03bf": "o", "\u03b1": "a", "\u03c1": "p", "\u0391": "A", "\u0392": "B", "\u0395": "E", "\u039f": "O",
})


def _normalize(text: str) -> str:
    """Forma confrontabile: NFKC, senza caratteri di formato/controllo invisibili (zero-width, soft hyphen, BOM),
    con gli omoglifi cirillici/greci piu' comuni ricondotti alle lettere latine."""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(ch for ch in text if ch in "\n\t\r" or unicodedata.category(ch) not in ("Cf", "Cc"))
    return text.translate(_CONFUSABLES)


def _strings(value):
    """Tutti i testi, CHIAVI dei dict incluse (un ordine nella chiave non deve sfuggire), normalizzati."""
    if isinstance(value, str):
        yield _normalize(value)
    elif isinstance(value, bytes):
        yield _normalize(value.decode("utf-8", errors="ignore"))
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(key)
            yield from _strings(item)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            yield from _strings(item)


_INTENT_KEYS = ("action_intent", "trading_intent")
_INTENT_KIND_FIELDS = ("kind", "domain", "kinds", "domains")
_BROKER_INTENT_FLAGS = ("broker_effect", "places_order", "requires_broker", "live_trading")
_BROKER_INTENT_KINDS = frozenset({
    "TRADING_ACTION", "BROKER", "BROKER_ORDER", "BROKER_OPEN", "BROKER_CLOSE", "BROKER_MODIFY", "BROKER_AUTHORIZE",
    "ORDER", "ORDERS", "EXECUTION", "LIVE_TRADING", "TRADE_EXECUTION", "ORDER_EXECUTION"})
_BENIGN_INTENT_KINDS = frozenset({
    "BUSINESS", "INFORMATIONAL", "ANALYSIS", "RESEARCH", "SHADOW", "REPLAY", "ENGINEERING", "DOCUMENTATION"})


def _intent_kinds(value):
    """Generi dichiarati in un valore di intento (stringa, lista, dict). None = forma non valida."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            sub = _intent_kinds(item)
            if sub is None:
                return None
            out.extend(sub)
        return out
    if isinstance(value, dict):
        out = []
        for field in _INTENT_KIND_FIELDS:
            if field in value:
                sub = _intent_kinds(value[field])
                if sub is None:
                    return None
                out.extend(sub)
        return out if out else None
    return None


def structured_intent_reason(*parts) -> str | None:
    """Restrizioni da intento strutturato (F08). Cerca `action_intent`/`trading_intent` in dict annidati. Non autorizza mai."""
    stack = list(parts)
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key in _INTENT_KEYS:
                if key in node:
                    value = node[key]
                    if isinstance(value, dict):
                        if any(value.get(flag) is True for flag in _BROKER_INTENT_FLAGS):
                            return "BROKER_STRUCTURED_INTENT"
                    kinds = _intent_kinds(value)
                    if kinds is None:
                        return "INTENT_UNRECOGNIZED"
                    for kind in kinds:
                        label = _normalize(kind).strip().upper() if isinstance(kind, str) else ""
                        if label in _BROKER_INTENT_KINDS:
                            return "BROKER_STRUCTURED_INTENT"
                        if label not in _BENIGN_INTENT_KINDS:
                            return "INTENT_UNRECOGNIZED"
            stack.extend(node.values())
        elif isinstance(node, (list, tuple, set, frozenset)):
            stack.extend(node)
    return None


_BARE_VERB = re.compile(
    r"\b(compra(?:re)?|acquista(?:re)?|vendi|vendere"
    r"|comprar|compre|vender|vende|"                      # es/pt
    r"ach[eè]te|acheter|vends|vendre|"                    # fr
    r"kaufe|kaufen|verkaufe|verkaufen)\b", re.I)
# Inglese: "buy"/"sell" sono anche sostantivi ("un ingresso buy") e infiniti in frasi di business ("to sell products"):
# contano solo in posizione imperativa (inizio frase o dopo then/and then/please/now) oppure con contesto finanziario + tempistica.
_EN_IMPERATIVE = re.compile(r"(?:^\s*|\b(?:then|and then|please|now|poi|quindi)\s+)(buy|sell|purchase)\b", re.I)
_EN_VERB_ANY = re.compile(r"\b(buy|sell|purchase)\b", re.I)
_FINANCIAL_CONTEXT = re.compile(
    r"\b(oro|gold|xauusd|xau|eurusd|gbpusd|usdjpy|forex|cfd|lott[oi]|lots?|mercato|mercati|posizion[ei]|position|"
    r"ordin[ei]|orders?|trade|trading|broker|mt5|metatrader|pips?|stop ?loss|take ?profit|sl|tp|bitcoin|btc|crypto|"
    r"criptovalut\w*|azioni|stocks?|indic[ei]|nasdaq|valut[ae]|leva|margin\w*|short|long|expert advisor|nxs_\w+|"
    # F08: strumenti non elencati che permettevano "parola commerciale + strumento" (coppie FX, indici, energia, cripto, derivati)
    r"(?:eur|usd|gbp|jpy|chf|aud|cad|nzd)\s*[/_ -]?\s*(?:eur|usd|gbp|jpy|chf|aud|cad|nzd)|"
    r"[a-z]{3}usd|usd[a-z]{3}|ethereum|ether|eth|solana|xrp|ripple|litecoin|sp500|spx500|spx|us500|us30|us100|nas100|dax|ger40|"
    r"dow jones|nikkei|ftse|futures?|etf|obbligazion\w*|derivati|wti|brent|crude|usoil|ukoil|argento|silver|xagusd|petrolio|"
    r"lotto|forex)\b",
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
    structured = structured_intent_reason(*parts)      # F08: prima i campi strutturati, poi il testo
    if structured:
        return structured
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
