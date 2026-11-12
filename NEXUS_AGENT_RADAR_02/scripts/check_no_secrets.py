"""Fail if a radar deliverable contains a credential-shaped string."""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = (
    re.compile(r"sk-or-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"gsk_[A-Za-z0-9]{8,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{8,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]{12,}"),
    re.compile(r"(OPENROUTER|GROQ|GEMINI|GOOGLE)_API_KEY\s*=\s*\S+"),
)


def main() -> int:
    hits = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in {".md", ".py", ".csv", ".txt", ".json"}:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for pattern in PATTERNS:
            if pattern.search(text):
                hits.append(f"{path.name}:{pattern.pattern}")
    if hits:
        print("SECRET_PATTERN", len(hits))
        return 1
    print("NO_SECRET_PATTERN", ROOT.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
