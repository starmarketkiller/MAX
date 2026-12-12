"""Incremental ledger reader. It does not approve a mission.

poll() still checkpoints before the caller acts. That legacy cursor is the
F-RL-21 window. read_pending() and commit_through() are the delivery cursor:
the offset moves only through events the caller names, in order, after the
delivery it needs is already durable.
"""
from __future__ import annotations

import json
import os
from pathlib import Path


class DeliveryWatcher:
    def __init__(self, ledger_path: Path, checkpoint_path: Path):
        self.ledger_path = Path(ledger_path)
        self.checkpoint_path = Path(checkpoint_path)
        self._seen: set[str] = set()
        self._consumed: set[str] = set()
        self.offset = 0
        self.committed_offset = 0
        if self.checkpoint_path.exists():
            saved = json.loads(self.checkpoint_path.read_text(encoding="utf-8"))
            self.offset = int(saved.get("offset") or 0)
            self.committed_offset = int(saved.get("committed_offset") or 0)
            self._seen = set(saved.get("seen") or [])
            self._consumed = set(saved.get("consumed") or [])

    def poll(self) -> list[dict]:
        if not self.ledger_path.exists():
            return []
        raw = self.ledger_path.read_bytes()
        if self.offset > len(raw):
            self.offset = 0
        chunk = raw[self.offset:]
        events = []
        start = 0
        while True:
            newline = chunk.find(b"\n", start)
            if newline < 0:
                break
            line = chunk[start:newline].rstrip(b"\r")
            self.offset += newline - start + 1
            start = newline + 1
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                events.append({"outcome": "UNREADABLE", "approved_by_watcher": False})
                continue
            event_id = event.get("event_id")
            if event_id in self._seen:
                continue
            if event_id:
                self._seen.add(event_id)
            event["approved_by_watcher"] = False
            events.append(event)
        self._store()
        return events

    def release_next(self, events: list[dict]) -> list[dict]:
        """Forward a pre-authorized next task. This is not an approval."""
        released = []
        for event in events:
            if event.get("approved_by_watcher") is True:
                continue
            if event.get("event_type") != "DELIVERED":
                continue
            payload = event.get("payload") or {}
            if payload.get("delivery_state") != "HISTORICAL_ACCEPTED":
                continue
            mission = payload.get("mission_id")
            attempt = payload.get("attempt_id")
            nxt = payload.get("next_task_id")
            if not all(isinstance(item, str) and item for item in (mission, attempt, nxt)):
                continue
            key = f"{mission}:{attempt}"
            if key in self._consumed:
                continue
            self._consumed.add(key)
            released.append({"next_task_id": nxt, "attempt_id": attempt,
                             "mission_id": mission, "approved": False})
        if released:
            self._store()
        return released

    def read_pending(self) -> list[dict]:
        """Events after the committed offset. This read does not move it."""
        return [event for event, _end in self._events_from(self.committed_offset)]

    def commit_through(self, event_ids: set[str]) -> int:
        """Advance through a prefix of pending events. A missing id stops the prefix."""
        if not self.ledger_path.exists():
            return 0
        committed = 0
        new_offset = self.committed_offset
        for event, end in self._events_from(self.committed_offset):
            event_id = event.get("event_id")
            if not event_id or event_id not in event_ids:
                break
            new_offset = end
            committed += 1
        if new_offset != self.committed_offset:
            self.committed_offset = new_offset
            self._store()
        return committed

    def _events_from(self, start: int) -> list[tuple[dict, int]]:
        if not self.ledger_path.exists():
            return []
        raw = self.ledger_path.read_bytes()
        if start > len(raw) or start < 0:
            start = 0
        events = []
        position = start
        while True:
            newline = raw.find(b"\n", position)
            if newline < 0:
                break
            line = raw[position:newline].rstrip(b"\r")
            end = newline + 1
            position = end
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                events.append(({"outcome": "UNREADABLE", "approved_by_watcher": False}, end))
                continue
            event["approved_by_watcher"] = False
            events.append((event, end))
        return events

    def _store(self) -> None:
        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({
            "offset": self.offset, "committed_offset": self.committed_offset,
            "seen": sorted(self._seen), "consumed": sorted(self._consumed),
        })
        temporary = self.checkpoint_path.with_name(self.checkpoint_path.name + ".tmp")
        temporary.write_text(payload, encoding="utf-8")
        os.replace(temporary, self.checkpoint_path)
