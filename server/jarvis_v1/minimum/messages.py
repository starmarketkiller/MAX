"""Append-only, hash-chained log of messages between agent identities (provenance + causal links).

Every record names its sender identity, its recipient, the messages it answers (in_reply_to) and the SHA-256
of its content; each record's hash covers the previous record's hash, so an edited or removed line breaks
verify_chain(). This is integrity against accidents and silent edits, not authenticity against an attacker
who can rewrite the whole file (no external anchor yet: open finding MA-F03)."""
import json
import threading
import uuid

from . import common

_LOCK = threading.Lock()
GENESIS = "0" * 64


def log_path():
    return common.state_dir() / "agent_messages.jsonl"


def _record_hash(rec):
    body = {k: v for k, v in rec.items() if k != "hash"}
    return common.sha256_text(json.dumps(body, ensure_ascii=False, sort_keys=True))


def post(mission_id, sender, recipient, kind, content, *, in_reply_to=(), meta=None):
    with _LOCK:
        records = common.read_jsonl(log_path())
        prev = records[-1]["hash"] if records and "hash" in records[-1] else GENESIS
        rec = {"seq": len(records) + 1, "msg_id": "MSG-" + uuid.uuid4().hex[:12], "mission_id": mission_id,
               "from": sender, "to": recipient, "kind": kind, "content": content,
               "content_sha256": common.sha256_text(content if isinstance(content, str) else json.dumps(content, sort_keys=True)),
               "in_reply_to": list(in_reply_to), "meta": meta or {}, "at": common.now_iso(), "prev_hash": prev}
        rec["hash"] = _record_hash(rec)
        common.append_jsonl(log_path(), rec)
        return rec


def get(msg_id):
    for r in common.read_jsonl(log_path()):
        if r.get("msg_id") == msg_id:
            return r
    return None


def for_mission(mission_id):
    return [r for r in common.read_jsonl(log_path()) if r.get("mission_id") == mission_id]


def verify_chain():
    prev = GENESIS
    records = common.read_jsonl(log_path())
    for i, r in enumerate(records, 1):
        if "_corrupt_line" in r or r.get("prev_hash") != prev or r.get("hash") != _record_hash(r) or r.get("seq") != i:
            return {"ok": False, "broken_at": i, "count": len(records)}
        prev = r["hash"]
    return {"ok": True, "count": len(records), "head": prev}
