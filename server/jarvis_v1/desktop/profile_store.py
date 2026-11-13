"""Owner profile for four confirmed categories. Chat never writes it."""
from __future__ import annotations

import json
from pathlib import Path

CATEGORIES = ("preferences", "goals", "tools", "projects")
SCHEMA_VERSION = 1


def empty_profile() -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "autonomy": {
            "value": 2,
            "verification": "CONFIRMED",
            "source": "owner-authorization-jv23",
        },
        "categories": {
            name: {"value": None, "verification": "UNKNOWN", "source": None}
            for name in CATEGORIES
        },
    }


class ProfileStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> dict:
        if not self.path.is_file():
            profile = empty_profile()
            self._write(profile)
            return profile
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("PROFILE_UNREADABLE")
        categories = data.get("categories") or {}
        for name in CATEGORIES:
            item = categories.get(name) or {}
            if item.get("verification") not in {"UNKNOWN", "CONFIRMED"}:
                item["verification"] = "UNKNOWN"
                item["value"] = None
                item["source"] = None
            categories[name] = {
                "value": item.get("value"),
                "verification": item.get("verification") or "UNKNOWN",
                "source": item.get("source"),
            }
        data["categories"] = categories
        autonomy = data.get("autonomy") or {}
        if autonomy.get("verification") != "CONFIRMED":
            autonomy = {"value": None, "verification": "UNKNOWN", "source": None}
        data["autonomy"] = autonomy
        return data

    def save_category(self, name: str, value: str | None) -> dict:
        if name not in CATEGORIES:
            raise KeyError(name)
        profile = self.load()
        text = (value or "").strip()
        if not text:
            profile["categories"][name] = {"value": None, "verification": "UNKNOWN", "source": None}
        else:
            profile["categories"][name] = {
                "value": text,
                "verification": "CONFIRMED",
                "source": "manual",
            }
        self._write(profile)
        return profile

    def _write(self, profile: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(self.path)
