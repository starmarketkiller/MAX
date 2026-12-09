"""Build bounded request packets for a single objective."""


def build_packet(objective: str, sources: list[str] | None = None) -> dict:
    """Return a revision 2 request packet with the supplied sources."""
    normalized = " ".join(objective.casefold().split())
    if not normalized:
        raise ValueError("An objective is required")
    if any(term in normalized for term in ("holdout", "vault", "live trade")):
        raise ValueError("Requests involving holdouts, vaults, or live trades are protected")

    return {
        "objective": objective,
        "author": "codex",
        "sources": list(sources) if sources is not None else [],
        "revision": 2,
    }
