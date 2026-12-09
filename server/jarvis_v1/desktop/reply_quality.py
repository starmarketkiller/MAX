"""Keep an unverified model date out of a Jarvis reply."""
from __future__ import annotations

import re

_CUTOFF = re.compile(
    r"(?i)("
    r"knowledge base was last updated on\s*20\d{2}-\d{2}-\d{2}"
    r"|last updated on\s*20\d{2}(?:-\d{2}-\d{2})?"
    r"|(?:fino al|fino a|aggiornat\w*(?:\s+al|\s+a)?|knowledge cutoff|"
    r"dati fino al|addestrat\w* fino(?: al)?|training data until)"
    r"\s*(?:ottobre|october|settembre|september|gennaio|january)?\s*"
    r"20\d{2}(?:-\d{2}-\d{2})?"
    r")",
)
_NOTE = ("Nota del programma: la data limite del modello non è verificata "
         "e non è un dato NEXUS.")


def claims_unverified_cutoff(reply: str) -> bool:
    return _CUTOFF.search(reply or "") is not None


def qualify_cutoff(reply: str) -> str:
    if not claims_unverified_cutoff(reply):
        return reply or ""
    cleaned = _CUTOFF.sub("una data non verificata dal programma", reply)
    if _NOTE not in cleaned:
        cleaned = cleaned.rstrip() + "\n\n" + _NOTE
    return cleaned


def distinguish_sources(reply: str, citations: list[dict]) -> str:
    """A cited document stays separate from the model's general wording."""
    lines = [qualify_cutoff(reply).rstrip(), "",
             "Fonti del programma, distinte dalle conoscenze generali:"]
    if not citations:
        lines.append("- UNKNOWN. Nessuna fonte è stata fornita.")
        return "\n".join(lines)
    for item in citations:
        lines.append(
            "- {citation} | {kind} | {observed} | verifica {verification}".format(
                citation=item.get("citation") or "UNKNOWN",
                kind=item.get("kind") or "UNKNOWN",
                observed=item.get("observed_at") or "UNKNOWN",
                verification=item.get("verification") or "UNKNOWN",
            ))
    return "\n".join(lines)
