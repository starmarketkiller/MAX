"""Reader gate taken from the local F2 deliveries.

A live read is not historical acceptance. READER_VERIFIED without the later
ACCEPTED seal stays ambiguous and is not run again. TIMEOUT is not promoted.
This does not close power-loss, cross-boot, or NTFS deadline-commit F2.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

RESEARCH = (
    Path(r"C:\Users\User\ClaudeWork\NEXUS_F2_EARLY_SUCCESS_GATE_01\HANDOFF.md"),
    Path(r"C:\Users\User\ClaudeWork\NEXUS_F2_SEAL_COHERENCE_01\HANDOFF.md"),
)
_NEEDLES = ("pre-receipt", "READER_VERIFIED")


def confirm_research() -> list[str] | None:
    found = []
    for path, needle in zip(RESEARCH, _NEEDLES):
        if not path.is_file() or needle not in path.read_text(encoding="utf-8"):
            return None
        found.append(str(path))
    return found


def next_activity(delivery_state: str) -> str:
    if delivery_state == "HISTORICAL_ACCEPTED":
        return "next-mission"
    return "hold"


def classify_link(delivery_state: str, *, transport: str) -> dict:
    """Name the F2 link. A local seal is preparation. A fixture stays synthetic.

    No caller on this path has a native transport, so real_transport stays
    false even when transport is the word native.
    """
    if transport == "synthetic":
        kind = "SYNTHETIC_FIXTURE"
        reason = "synthetic fixture; not an operational channel"
    elif transport == "native":
        kind = "PREPARATION"
        reason = "native transport is not wired; nothing was sent"
    else:
        kind = "PREPARATION"
        reason = "local reader seal; power-loss and cross-boot F2 stay open"
    return {
        "kind": kind,
        "real_transport": False,
        "f2_closed": False,
        "delivery_state": delivery_state,
        "reason": reason,
    }


def _replace(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".f2-replace-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


class ReaderGate:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.handoff = self.folder / "HANDOFF.json"
        self.fence = self.folder / "FENCE.json"

    def seal(self, body: dict, *, deadline: float, attempt_id: str,
             stop_after: str | None = None) -> str:
        sources = confirm_research()
        if sources is None:
            return "RESEARCH_UNCONFIRMED"
        if not isinstance(attempt_id, str) or len(attempt_id) != 32:
            return "AMBIGUOUS"
        self.attempt_id = attempt_id
        started = time.monotonic()
        raw = (json.dumps(body, indent=2, sort_keys=True) + "\n").encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        _replace(self.handoff, raw)
        if self.handoff.read_bytes() != raw:
            return self._mark("TIMEOUT", digest, deadline, started, None, None, sources)
        verified_at = time.monotonic()
        if verified_at >= deadline:
            return self._mark("TIMEOUT", digest, deadline, started, None, None, sources)
        receipt = self._payload("READER_VERIFIED", digest, deadline, started, verified_at, None, sources)
        _replace(self.fence, receipt)
        if self.fence.read_bytes() != receipt:
            return "AMBIGUOUS"
        if stop_after == "READER_VERIFIED":
            return "READER_VERIFIED"
        observed = time.monotonic()
        if not (started <= verified_at <= observed < deadline):
            return "AMBIGUOUS"
        accepted = self._payload("ACCEPTED", digest, deadline, started, verified_at, observed, sources)
        _replace(self.fence, accepted)
        if self.fence.read_bytes() != accepted:
            return "AMBIGUOUS"
        return "ACCEPTED"

    def recover(self, attempt_id: str) -> str:
        if not self.fence.exists():
            return "ABSENT"
        try:
            fence = json.loads(self.fence.read_text(encoding="utf-8"))
        except ValueError:
            return "AMBIGUOUS"
        if fence.get("attempt_id") != attempt_id:
            return "ATTEMPT_MISMATCH"
        state = fence.get("state")
        if state == "TIMEOUT":
            return "TIMEOUT"
        if state != "ACCEPTED":
            return "AMBIGUOUS"
        try:
            started = float(fence["started"])
            verified_at = float(fence["verified_at"])
            accepted_at = float(fence["accepted_at"])
            deadline = float(fence["deadline"])
        except (KeyError, TypeError, ValueError):
            return "AMBIGUOUS"
        if not (started <= verified_at <= accepted_at < deadline):
            return "AMBIGUOUS"
        try:
            raw = self.handoff.read_bytes()
        except OSError:
            return "AMBIGUOUS"
        if hashlib.sha256(raw).hexdigest() != fence.get("digest"):
            return "AMBIGUOUS"
        return "HISTORICAL_ACCEPTED"

    def _mark(self, state, digest, deadline, started, verified_at, accepted_at, sources) -> str:
        payload = self._payload(state, digest, deadline, started, verified_at, accepted_at, sources)
        _replace(self.fence, payload)
        return state

    def _payload(self, state, digest, deadline, started, verified_at, accepted_at, sources) -> bytes:
        body = {
            "state": state, "digest": digest, "deadline": deadline, "started": started,
            "verified_at": verified_at, "accepted_at": accepted_at,
            "attempt_id": self.attempt_id, "research": sources, "f2_closed": False,
        }
        return (json.dumps(body, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
