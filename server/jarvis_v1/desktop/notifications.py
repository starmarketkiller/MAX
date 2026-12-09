"""Local notification history. Windows toasts and iPhone stay off."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

WINDOWS_TOAST_ENABLED = False
IPHONE_ENABLED = False


class NotificationLog:
    def __init__(self, path: Path):
        self.path = Path(path)

    def entries(self) -> list[dict]:
        if not self.path.is_file():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []

    def add(self, title: str, body: str) -> dict:
        item = {
            "at": datetime.now(timezone.utc).isoformat(),
            "title": title,
            "body": body,
            "windows_delivered": False,
            "iphone_delivered": False,
        }
        items = self.entries()
        items.append(item)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        return item

    def deliver_windows_toast(self, title: str, body: str) -> dict:
        recorded = self.add(title, body)
        if WINDOWS_TOAST_ENABLED:
            raise RuntimeError("toast flag cannot enable delivery in this build")
        return {**recorded, "delivered": False, "reason": "WINDOWS_TOAST_DISABLED"}
