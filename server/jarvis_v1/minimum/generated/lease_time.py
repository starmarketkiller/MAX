"""Secondi residui di un lease — written by agent-a (code sha d576797cef95), reviewed by agent-b; acceptance tests + independent oracle passed in AppContainer.
Mission MA-013, attempt 1, impl MSG-441dd318cb74, review MSG-ca6d5af66aa5, receipt mac c0e1a509c9f17eca. CANDIDATE: not loaded by services until qualified."""
import datetime
import math

def lease_seconds_left(expires_at: str, now: str) -> int:
    """
    Calcola i secondi interi da now a expires_at.

    Args:
        expires_at: L'orario di scadenza in formato ISO 8601 con fuso orario esplicito.
        now: L'orario corrente in formato ISO 8601 con fuso orario esplicito.

    Returns:
        I secondi interi da now a expires_at, arrotondati per difetto.
        Restituisce 0 se il lease è già scaduto.
    """
    if not isinstance(expires_at, str) or not isinstance(now, str):
        raise TypeError("Argomenti non stringa")

    def parse(s):
        try:
            d = datetime.datetime.fromisoformat(s[:-1] + '+00:00' if s.endswith('Z') else s)
            if d.tzinfo is None:
                raise ValueError
            return d
        except ValueError:
            raise ValueError

    expires_datetime = parse(expires_at)
    now_datetime = parse(now)

    delta = (expires_datetime - now_datetime).total_seconds()

    return max(0, math.floor(delta))
