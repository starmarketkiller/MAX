"""Incremental ledger reader. It does not approve a mission."""
from __future__ import annotations

import json
from pathlib import Path


class DeliveryWatcher:
    def __init__(self, ledger_path: Path, checkpoint_path: Path):
        self.ledger_path = Path(ledger_path)
        self.checkpoint_path = Path(checkpoint_path)
        self._seen: set[str] = set()
        self.offset = 0
        if self.checkpoint_path.exists():
            saved = json.loads(self.checkpoint_path.read_text(encoding="utf-8"))
            self.offset = int(saved.get("offset") or 0)
            self._seen = set(saved.get("seen") or [])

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

    def _store(self) -> None:
        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        self.checkpoint_path.write_text(json.dumps({
            "offset": self.offset, "seen": sorted(self._seen),
        }), encoding="utf-8")
