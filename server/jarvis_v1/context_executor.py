"""Read the allowed source and the cited research. Not an LLM."""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path


def main() -> int:
    if not os.environ.get("NEXUS_CLAIM_TOKEN"):
        return 2
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    source = Path(request["source"]).read_text(encoding="utf-8")
    research = Path(request["research"]).read_text(encoding="utf-8")[:400]
    packet = {
        "objective": request["objective"],
        "skill": request["skill"],
        "constraints": request["constraints"],
        "files_allowed": request["files_allowed"],
        "research_excerpt": research,
        "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "executor": "context-process",
        "kind": "deterministic",
        "pid": os.getpid(),
    }
    raw = json.dumps(packet, sort_keys=True).encode("utf-8")
    Path(request["out"]).write_bytes(raw)
    print(json.dumps({"pid": os.getpid(), "context_bytes": len(raw)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
