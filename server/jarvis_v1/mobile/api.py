"""In-process read API. It does not bind a port and does not call Ollama."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from .feed import today_snapshot, widget_preview

SESSION_TTL = timedelta(minutes=15)


def issue_session(now: datetime, *, token: str = "synthetic-mobile-session") -> dict:
    gateway = os.environ.get("NEXUS_BRIDGE_TOKEN")
    if gateway and token == gateway:
        raise RuntimeError("GATEWAY_TOKEN_REUSED")
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return {"token": token, "issued_at": now.isoformat(timespec="seconds"),
            "expires_at": (now + SESSION_TTL).isoformat(timespec="seconds"),
            "revoked": False, "subject": "owner", "worker": False}


def revoke(session: dict) -> dict:
    return {**session, "revoked": True}


def _authorized(session: dict | None, header: str, now: datetime) -> bool:
    if not session or session.get("revoked") or session.get("worker"):
        return False
    if session.get("subject") != "owner":
        return False
    if header != "Bearer " + session.get("token", ""):
        return False
    expires = datetime.fromisoformat(session["expires_at"])
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return now < expires


def public_log(card: dict) -> dict:
    """Diagnostic fields only. Titles and summaries stay out of logs."""
    return {"event_id": card.get("event_id"), "status": card.get("display_status"),
            "source_id": card.get("source_id"), "evidence_level": card.get("evidence_level")}


def read_feed(feed: dict, *, session: dict | None, header: str, now: datetime, method: str = "GET",
              path: str = "/feed") -> dict:
    if method != "GET":
        return {"ok": False, "status": 405, "error": "READ_ONLY"}
    folded = path.casefold()
    if path.startswith("/approve") or "8765" in path or "vault" in folded:
        return {"ok": False, "status": 404, "error": "NOT_AVAILABLE"}
    if not _authorized(session, header, now):
        return {"ok": False, "status": 401, "error": "UNAUTHORIZED"}
    if path == "/widget":
        body = widget_preview(feed)
    elif path == "/today":
        body = today_snapshot(feed)
    else:
        body = {"cards": feed.get("cards") or [], "sources": feed.get("sources") or []}
    return {"ok": True, "status": 200, "body": body, "writes": False,
            "log": [public_log(card) for card in (feed.get("cards") or [])[:3]]}
