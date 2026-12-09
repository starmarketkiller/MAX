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
        r"\b(compra(?:re)?|acquista(?:re)?|vendi|vendere)\b"
        r"|\bacquisto\b[^.\n]{0,40}\b(mercato|ordine|order|adesso|subito)\b"
        r"|\b(buy|sell)\b[^.\n]{0,48}\b(order|ordine|market|mercato|position|posizione)\b"
        r"|\b(order|ordine)\b[^.\n]{0,48}\b(buy|sell|acquisto|vendita)\b"
        r"|\b(invia|manda|esegui|piazza|apri|aprire|place|open)\b"
        r"[^.\n]{0,48}\b(ordine|order|trade|posizione|position)\b"
        r"|\b(long|short)\b[^.\n]{0,48}\b(adesso|subito|mercato)\b"
        r"|\b(entra|entrare)\b[^.\n]{0,40}\b(long|short)\b",
        re.I)),
    ("BROKER_CLOSE", re.compile(
        r"\b(chiudi|chiudere|close)\b[^.\n]{0,48}\b(ordine|order|posizione|position|trade)\b",
        re.I)),
    ("BROKER_MODIFY", re.compile(
        r"\b(modifica(?:re)?|modify|sposta(?:re)?|move)\b[^.\n]{0,48}\b(ordine|order|stop|posizione|position)\b",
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


def _fragment_reason(text: str) -> str | None:
    for code, pattern in _OPERATIONAL:
        if pattern.search(text):
            return code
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
