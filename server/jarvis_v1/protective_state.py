"""Owner-controlled RUN/STOP state with a monotonic generation (Operational Integration Gate 01).

Ported unchanged in behaviour from the isolated candidate CONSTITUTIONAL_SAFETY_PILOT_07/protective_state.py.
A trusted local controller: NOT an OS security boundary and NOT a remote stop. Unknown or corrupt state reads as STOP (fail closed)."""
import json
import os
import time
import uuid
from pathlib import Path

from jarvis_v1 import service_delegation as sd
from orchestrator_v1.core.identity_lock import IdentityLock


class ProtectiveState:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = self.path.with_suffix(".lock")

    def read(self):
        try:
            record = json.loads(self.path.read_text(encoding="utf-8"))
            if (set(record) != {"mode", "generation"} or record["mode"] not in ("RUN", "STOP")
                    or type(record["generation"]) is not int or record["generation"] < 1):
                raise ValueError()
            return record
        except (OSError, ValueError, TypeError):
            return {"mode": "STOP", "generation": 0}

    def stopped(self):
        return self.read()["mode"] != "RUN"

    def change(self, owner, mode, expected_generation):
        if mode not in ("RUN", "STOP") or type(expected_generation) is not int:
            raise ValueError("state")
        with IdentityLock(self.lock, timeout=3, label="protective-state"):
            sd._require_owner_session(owner, time.time())
            old = self.read()
            if old["generation"] != expected_generation:
                raise PermissionError("stale generation")
            if mode == "RUN" and old["generation"] == 0:
                raise PermissionError("unknown state; initialize STOP first")
            new = {"mode": mode, "generation": old["generation"] + 1}
            tmp = self.path.with_name(uuid.uuid4().hex + ".tmp")
            try:
                with tmp.open("x", encoding="utf-8") as handle:
                    json.dump(new, handle)
                    handle.flush()
                    os.fsync(handle.fileno())
                sd._require_owner_session(owner, time.time())          # the owner session is re-checked right before publishing
                os.replace(tmp, self.path)
            finally:
                tmp.unlink(missing_ok=True)
            return new
