"""Apply one bounded repair. This process does not call a model."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from jarvis_v1.free_coding_worker import FreeCodingWorkerHandler
from jarvis_v1.resource_plan import render_status


def bind_attempt(source: str) -> str:
    signature = "def recover(self, attempt_id: str) -> str:"
    if signature in source:
        return source
    old = "def recover(self) -> str:"
    if old not in source:
        raise ValueError("recover signature missing")
    source = source.replace(old, signature, 1)
    needle = '        state = fence.get("state")\n'
    if needle not in source:
        raise ValueError("state line missing")
    return source.replace(
        needle,
        needle + '        if fence.get("attempt_id") != attempt_id:\n'
        '            return "ATTEMPT_MISMATCH"\n',
        1)


def main() -> int:
    if not os.environ.get("NEXUS_CLAIM_TOKEN"):
        return 2
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    root = Path(request["project_root"])
    if request["mode"] == "bind":
        content = bind_attempt(Path(request["source"]).read_text(encoding="utf-8"))
        summary = "Bind recover() to the attempt id."
    elif request["mode"] == "status":
        content = render_status(request)
        summary = "Record the route and the technology states."
    elif request["mode"] == "follow":
        content = (
            '"""Deterministic follow-up. Not a model inference."""\n'
            f'NEXT_TASK = "{request["next_task_id"]}"\n'
            f'ATTEMPT = "{request["attempt_id"]}"\n'
        )
        summary = "Record the authorized next step."
    else:
        return 3
    handler = FreeCodingWorkerHandler(project_root=root)
    record = {"manifest": {"files_allowed": request["files_allowed"],
                           "files_forbidden": [".env", "holdout", "vault/"]}}
    clean = handler._validate_changes(record, {"summary": summary, "changes": [
        {"path": request["relative"], "content": content}]})
    target = root / clean[0]["path"]
    target.write_text(clean[0]["content"], encoding="utf-8")
    print(json.dumps({"pid": os.getpid(), "path": clean[0]["path"], "kind": "deterministic"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
