"""Project verified events into feed cards. This store is not a source of truth."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .schema import parse_event

EVIDENCE_RANK = {"real": 4, "partial": 3, "synthetic": 2, "unverified": 1}
BLOCKED = {"BLOCKED", "ESCALATION_REQUIRED"}


def _moment(value: str) -> datetime:
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def band(card: dict) -> int:
    verified = card["evidence_level"] == "real"
    if verified and card["severity"] == "critical":
        return 0
    if verified and card["event_type"] == "decision" and card["requires_user_action"]:
        return 1
    if verified and card["status"] in BLOCKED:
        return 2
    if card["verified_completion"]:
        return 3
    if card["severity"] == "critical":
        return 4
    if card["event_type"] == "decision" and card["requires_user_action"]:
        return 5
    if card["status"] in BLOCKED:
        return 6
    if card["status"] == "COMPLETED":
        return 7
    if card["event_type"] == "opportunity":
        return 9
    return 8


def _merge(current: dict | None, incoming: dict) -> dict:
    if current is None:
        return incoming
    better = incoming if EVIDENCE_RANK[incoming["evidence_level"]] >= EVIDENCE_RANK[current["evidence_level"]] else current
    other = current if better is incoming else incoming
    merged = dict(better)
    merged["occurred_at"] = min(current["occurred_at"], incoming["occurred_at"])
    merged["observed_at"] = max(current["observed_at"], incoming["observed_at"])
    merged["source_ids"] = sorted(set(current.get("source_ids", [current["source_id"]]))
                                  | set(incoming.get("source_ids", [incoming["source_id"]]))
                                  | {other["source_id"], better["source_id"]})
    merged["source_id"] = better["source_id"]
    return merged


def _present(card: dict, sources: dict, now: datetime, stale_after: timedelta) -> dict:
    names = card.get("source_ids") or [card["source_id"]]
    statuses = [(sources.get(name) or {}).get("status") or "UNKNOWN" for name in names]
    if "online" in statuses:
        source_status = "online"
    elif "offline" in statuses:
        source_status = "offline"
    else:
        source_status = "UNKNOWN"
    card["source_status"] = source_status
    card["is_stale"] = bool(card.get("is_stale")) or _moment(card["observed_at"]) < now - stale_after
    if source_status == "offline":
        card["display_status"] = "OFFLINE"
    elif source_status == "UNKNOWN":
        card["display_status"] = "UNKNOWN"
    elif card["is_stale"]:
        card["display_status"] = "STALE"
    else:
        card["display_status"] = card["status"]
    card["_projected"] = True
    return card


def project(raw_events: list[dict], *, sources: dict, now: datetime,
            retained: list[dict] | None = None, stale_after: timedelta = timedelta(hours=48)) -> dict:
    """Deduplicate, mark stale or offline sources, and sort. Retained ids are kept."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    cards: dict[str, dict] = {}
    for item in list(retained or []) + list(raw_events or []):
        event = item if item.get("_projected") is True else parse_event(item)
        card = dict(event)
        card["source_ids"] = list(event.get("source_ids") or [event["source_id"]])
        cards[card["event_id"]] = _merge(cards.get(card["event_id"]), card)
    presented = [_present(card, sources, now, stale_after) for card in cards.values()]
    presented.sort(key=lambda card: (band(card), -_moment(card["occurred_at"]).timestamp()))
    source_rows = [{"source_id": key, "status": value.get("status") or "UNKNOWN",
                    "version": value.get("version") or "UNKNOWN"}
                   for key, value in sorted(sources.items())]
    return {"schema_version": 1, "synthetic": True, "live_services": False,
            "cards": presented, "sources": source_rows}


def _availability(sources: list[dict], cards: list[dict]) -> str:
    if not sources:
        return "UNKNOWN"
    statuses = [item.get("status") or "UNKNOWN" for item in sources]
    if any(status == "offline" for status in statuses):
        return "OFFLINE"
    if any(status != "online" for status in statuses):
        return "UNKNOWN"
    if any(card.get("is_stale") for card in cards):
        return "STALE"
    return "AVAILABLE"


def today_snapshot(feed: dict) -> dict:
    """Counts only fresh real observations. A missing source stays empty, not zero."""
    cards = feed.get("cards") or []
    sources = feed.get("sources") or []
    availability = _availability(sources, cards)
    real = [card for card in cards if card["evidence_level"] == "real"]
    fresh = [card for card in real if not card.get("is_stale")]

    def count(predicate) -> int | None:
        if availability in {"UNKNOWN", "OFFLINE"}:
            return None
        return sum(1 for card in fresh if predicate(card))

    last = max(real, key=lambda card: card["occurred_at"], default=None)
    return {
        "nexus_status": availability,
        "last_verified_at": None if last is None else last["occurred_at"],
        "last_verified_is_stale": bool(last and last.get("is_stale")),
        "verified_pending_decisions": count(lambda card: card["event_type"] == "decision" and card["requires_user_action"]),
        "verified_blocked_tasks": count(lambda card: card["status"] in BLOCKED),
        "observed_active_agents": count(lambda card: card["event_type"] == "agent" and card["status"] == "RUNNING"),
        "verified_critical": count(lambda card: card["severity"] == "critical"),
        "synthetic_not_counted": sum(1 for card in cards if card["evidence_level"] != "real"),
        "counts_are_verified_only": True,
    }


def widget_preview(feed: dict) -> dict:
    snapshot = today_snapshot(feed)
    highlights = feed.get("cards", [])[:3]
    return {
        "kind": "widget_preview",
        "native_widget": False,
        "nexus_status": snapshot["nexus_status"],
        "last_verified_at": snapshot["last_verified_at"],
        "verified_pending_decisions": snapshot["verified_pending_decisions"],
        "verified_blocked_tasks": snapshot["verified_blocked_tasks"],
        "observed_active_agents": snapshot["observed_active_agents"],
        "highlights": [{"event_id": card["event_id"], "title": card["title"],
                        "display_status": card["display_status"],
                        "evidence_level": card["evidence_level"]} for card in highlights],
        "feed_href": "#timeline",
        "conversation_href": None,
        "conversation_note": "La chat testuale è sul computer. Questa anteprima non la apre.",
    }


def visible_cards(cards: list[dict], *, feed_filter: str = "all", unread: bool = False,
                  waiting: bool = False, priority: bool = False, seen: set[str] | None = None) -> list[dict]:
    seen = seen or set()
    selected = []
    for card in cards:
        if feed_filter == "nexus" and not str(card["project_id"]).startswith("NEXUS"):
            continue
        if feed_filter == "jarvis" and not str(card["project_id"]).startswith("JARVIS"):
            continue
        if feed_filter == "agents" and card["event_type"] != "agent":
            continue
        if feed_filter == "tasks" and card["event_type"] != "task":
            continue
        if feed_filter == "decisions" and card["event_type"] != "decision":
            continue
        if feed_filter == "alerts" and card["severity"] not in {"critical", "high"}:
            continue
        if feed_filter == "completed" and card["status"] != "COMPLETED":
            continue
        if unread and card["event_id"] in seen:
            continue
        if waiting and not card["requires_user_action"]:
            continue
        if priority and band(card) > 6:
            continue
        selected.append(card)
    return selected
