"""Verify Ed25519 attestations. This module never signs and never holds a private key.

Ed25519 is the signature in RFC 8032. A content hash is not a signature.
A file this Windows token can rewrite is not an authority and is not an
anti-rollback boundary.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .authority import _shared_privilege

_TOKEN = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_STATE = re.compile(r"^[A-Z_]{1,32}$")
_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$")
_SCHEMA = 1
_REPORT_KEYS = {
    "attestation_id", "authority_id", "content_sha256", "issued_at", "key_id",
    "kind", "mission_id", "revision", "schema_version", "sequence", "state",
}
_CHECKPOINT_KEYS = {
    "attestation_id", "authority_id", "bindings", "issued_at", "key_id", "kind",
    "revocations", "schema_version", "sequence", "stream_id",
}
_ROTATION_KEYS = {
    "attestation_id", "authority_id", "issued_at", "key_id", "kind", "new_key_id",
    "new_public_key", "schema_version", "sequence",
}
_REVOCATION_KEYS = {
    "attestation_id", "authority_id", "issued_at", "key_id", "kind", "reason",
    "schema_version", "sequence", "target_attestation_id", "target_content_sha256",
}
_BINDING_KEYS = {"attestation_id", "content_sha256", "mission_id", "revision", "sequence"}
_CACHE_KEYS = {"authority_id", "keys", "retired", "revoked", "seen", "stream_id", "watermark"}


class _DuplicateKey(ValueError):
    pass


class Verdict:
    def __init__(self, code: str, accepted: bool = False):
        self.code = code
        self.accepted = accepted


class TrustRoot:
    """Public keys and the watermark already verified. No private key field exists."""

    def __init__(self, authority_id: str, stream_id: str, keys: dict[str, bytes],
                 retired: set[str] | None = None, watermark: int | None = None,
                 seen: dict | None = None, revoked: set[str] | None = None,
                 control: dict | None = None):
        self.authority_id = authority_id
        self.stream_id = stream_id
        self.keys = dict(keys)
        self.retired = set(retired or ())
        self.watermark = watermark
        self.seen = dict(seen or {})
        self.revoked = set(revoked or ())
        self.control = dict(control or {})

    @classmethod
    def create(cls, authority_id: str, stream_id: str, key_id: str, public_key: bytes) -> "TrustRoot":
        if len(public_key) != 32:
            raise ValueError("PUBLIC_KEY_LENGTH")
        return cls(authority_id, stream_id, {key_id: public_key})

    def clone(self) -> "TrustRoot":
        return TrustRoot(
            self.authority_id, self.stream_id, self.keys, self.retired,
            self.watermark, self.seen, self.revoked, self.control,
        )

    def with_key(self, key_id: str, public_key: bytes) -> "TrustRoot":
        copied = self.clone()
        copied.keys[key_id] = public_key
        return copied


def canonical(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _pairs(pairs):
    seen = set()
    for key, _value in pairs:
        if key in seen:
            raise _DuplicateKey(key)
        seen.add(key)
    return dict(pairs)


def parse_json(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs), None
    except _DuplicateKey:
        return None, "DUPLICATE_KEY"
    except (UnicodeError, json.JSONDecodeError):
        return None, "INVALID_SCHEMA"


def storage_independence(path: Path) -> str:
    """Same-account write access is not a trust boundary."""
    try:
        if not path.is_file():
            return "AUTHORITY_SEPARATION_UNVERIFIED"
        shared = _shared_privilege(path)
    except OSError:
        return "AUTHORITY_SEPARATION_UNVERIFIED"
    if shared is None or shared:
        return "AUTHORITY_SEPARATION_UNVERIFIED"
    return "INDEPENDENT"


def load_trust_file(path: Path):
    """Refuse a trust file this token can replace. The bytes are not installed."""
    if storage_independence(path) != "INDEPENDENT":
        return None, "AUTHORITY_SEPARATION_UNVERIFIED"
    return None, "AUTHORITY_SEPARATION_UNVERIFIED"


def anti_rollback_gate(path: Path) -> str:
    """The host gate is not passed. A writable checkpoint can be replaced."""
    if storage_independence(path) != "INDEPENDENT":
        return "ANTI_ROLLBACK_UNVERIFIED"
    return "AUTHORITY_SEPARATION_UNVERIFIED"


def _token(value) -> bool:
    return isinstance(value, str) and bool(_TOKEN.fullmatch(value))


def _sequence(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _common(payload: dict, kind: str, keys: set[str]) -> bool:
    if set(payload) != keys or payload.get("kind") != kind or payload.get("schema_version") != _SCHEMA:
        return False
    if not _token(payload.get("authority_id")) or not _token(payload.get("key_id")):
        return False
    if not _token(payload.get("attestation_id")) or not _sequence(payload.get("sequence")):
        return False
    return bool(_TIME.fullmatch(payload.get("issued_at") or ""))


def _valid_payload(payload: dict) -> bool:
    kind = payload.get("kind") if isinstance(payload, dict) else None
    if kind == "report_attestation":
        return (
            _common(payload, kind, _REPORT_KEYS)
            and _token(payload.get("mission_id"))
            and _sequence(payload.get("revision"))
            and isinstance(payload.get("content_sha256"), str)
            and bool(_HEX64.fullmatch(payload["content_sha256"]))
            and isinstance(payload.get("state"), str)
            and bool(_STATE.fullmatch(payload["state"]))
        )
    if kind == "checkpoint":
        return _common(payload, kind, _CHECKPOINT_KEYS) and _token(payload.get("stream_id")) and _bindings(payload)
    if kind == "key_rotation":
        public = payload.get("new_public_key")
        return (
            _common(payload, kind, _ROTATION_KEYS)
            and _token(payload.get("new_key_id"))
            and isinstance(public, str)
            and len(public) == 64
            and all(char in "0123456789abcdef" for char in public)
        )
    if kind == "revocation":
        return (
            _common(payload, kind, _REVOCATION_KEYS)
            and _token(payload.get("target_attestation_id"))
            and isinstance(payload.get("target_content_sha256"), str)
            and bool(_HEX64.fullmatch(payload["target_content_sha256"]))
            and isinstance(payload.get("reason"), str)
            and bool(_STATE.fullmatch(payload["reason"]))
        )
    return False


def _bindings(payload: dict) -> bool:
    rows = payload.get("bindings")
    revoked = payload.get("revocations")
    if not isinstance(rows, list) or not isinstance(revoked, list):
        return False
    if any(not _token(item) for item in revoked) or len(revoked) != len(set(revoked)):
        return False
    identities = set()
    revisions = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != _BINDING_KEYS:
            return False
        if not _token(row["attestation_id"]) or not _token(row["mission_id"]):
            return False
        if not _sequence(row["revision"]) or not _sequence(row["sequence"]):
            return False
        if not isinstance(row["content_sha256"], str) or not _HEX64.fullmatch(row["content_sha256"]):
            return False
        if row["attestation_id"] in identities or (row["mission_id"], row["revision"]) in revisions:
            return False
        identities.add(row["attestation_id"])
        revisions.add((row["mission_id"], row["revision"]))
    return True


def _signature_ok(trust: TrustRoot, payload: dict, signature: bytes):
    key_id = payload["key_id"]
    if key_id in trust.retired:
        return None, "KEY_REVOKED"
    public = trust.keys.get(key_id)
    if public is None:
        return None, "UNKNOWN_KEY"
    if len(signature) != 64:
        return None, "SIGNATURE_INVALID"
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(signature, canonical(payload))
    except (InvalidSignature, ValueError):
        return None, "SIGNATURE_INVALID"
    if payload["authority_id"] != trust.authority_id:
        return None, "AUTHORITY_MISMATCH"
    return public, None


def _open_envelope(raw: bytes, trust: TrustRoot):
    envelope, reason = parse_json(raw)
    if reason:
        return None, Verdict(reason)
    if not isinstance(envelope, dict) or set(envelope) != {"algorithm", "payload", "signature"}:
        return None, Verdict("INVALID_SCHEMA")
    if envelope["algorithm"] != "Ed25519":
        return None, Verdict("INVALID_SCHEMA")
    payload = envelope["payload"]
    if not isinstance(payload, dict) or not _valid_payload(payload):
        return None, Verdict("INVALID_SCHEMA")
    try:
        signature = bytes.fromhex(envelope["signature"])
    except (TypeError, ValueError):
        return None, Verdict("SIGNATURE_INVALID")
    if envelope["signature"] != signature.hex():
        return None, Verdict("SIGNATURE_INVALID")
    _public, reason = _signature_ok(trust, payload, signature)
    if reason:
        return None, Verdict(reason)
    return payload, None


def _digest_owner(trust: TrustRoot, mission_id: str, revision: int, digest: str, attestation_id: str):
    for seen_id, row in trust.seen.items():
        if seen_id == attestation_id:
            continue
        if row["mission_id"] == mission_id and row["revision"] == revision and row["content_sha256"] != digest:
            return "CONFLICT"
    return None


def verify_report(document: bytes, raw: bytes, trust: TrustRoot):
    """Jarvis step: signature, then the signed digest against the bytes just read."""
    payload, failed = _open_envelope(raw, trust)
    if failed:
        return failed, trust
    if payload["kind"] != "report_attestation":
        return Verdict("INVALID_SCHEMA"), trust
    digest = hashlib.sha256(document).hexdigest()
    if payload["content_sha256"] != digest:
        return Verdict("DIGEST_MISMATCH"), trust
    if payload["attestation_id"] in trust.revoked:
        return Verdict("REVOKED"), trust
    seen = trust.seen.get(payload["attestation_id"])
    if seen is not None:
        same = (
            seen["content_sha256"] == digest
            and seen["sequence"] == payload["sequence"]
            and seen["mission_id"] == payload["mission_id"]
            and seen["revision"] == payload["revision"]
        )
        return (Verdict("IDEMPOTENT"), trust) if same else (Verdict("CONFLICT"), trust)
    if _digest_owner(trust, payload["mission_id"], payload["revision"], digest, payload["attestation_id"]):
        return Verdict("CONFLICT"), trust
    if trust.watermark is None:
        return Verdict("NO_BASELINE"), trust
    if payload["sequence"] < trust.watermark:
        return Verdict("ROLLBACK"), trust
    if payload["sequence"] != trust.watermark + 1:
        return Verdict("CONFLICT" if payload["sequence"] == trust.watermark else "SEQUENCE_GAP"), trust
    updated = trust.clone()
    updated.seen[payload["attestation_id"]] = {
        "content_sha256": digest,
        "sequence": payload["sequence"],
        "mission_id": payload["mission_id"],
        "revision": payload["revision"],
    }
    updated.watermark = payload["sequence"]
    return Verdict("ACCEPTED", True), updated


def _sequence_gate(sequence: int, watermark: int | None) -> str | None:
    if watermark is None:
        return "NO_BASELINE"
    if sequence < watermark:
        return "ROLLBACK"
    if sequence == watermark:
        return "CONFLICT"
    if sequence != watermark + 1:
        return "SEQUENCE_GAP"
    return None


def apply_checkpoint(raw: bytes, trust: TrustRoot):
    payload, failed = _open_envelope(raw, trust)
    if failed:
        return failed, trust
    if payload["kind"] != "checkpoint" or payload["stream_id"] != trust.stream_id:
        return Verdict("INVALID_SCHEMA"), trust
    if trust.control.get("checkpoint_bytes") == canonical(payload):
        return Verdict("IDEMPOTENT"), trust
    if trust.watermark is not None and payload["sequence"] < trust.watermark:
        return Verdict("ROLLBACK"), trust
    if trust.watermark is not None and payload["sequence"] == trust.watermark:
        same = trust.control.get("checkpoint_bytes") == canonical(payload)
        return Verdict("IDEMPOTENT" if same else "CONFLICT"), trust
    updated = trust.clone()
    updated.watermark = payload["sequence"]
    updated.revoked = set(payload["revocations"])
    updated.seen = {
        row["attestation_id"]: {
            "content_sha256": row["content_sha256"],
            "sequence": row["sequence"],
            "mission_id": row["mission_id"],
            "revision": row["revision"],
        }
        for row in payload["bindings"]
    }
    updated.control["checkpoint"] = payload["attestation_id"]
    updated.control["checkpoint_bytes"] = canonical(payload)
    return Verdict("ACCEPTED", True), updated


def apply_rotation(raw: bytes, trust: TrustRoot):
    payload, failed = _open_envelope(raw, trust)
    if failed:
        return failed, trust
    if payload["kind"] != "key_rotation":
        return Verdict("INVALID_SCHEMA"), trust
    known = trust.control.get(payload["attestation_id"])
    if known is not None:
        return (Verdict("IDEMPOTENT"), trust) if known == canonical(payload) else (Verdict("CONFLICT"), trust)
    gate = _sequence_gate(payload["sequence"], trust.watermark)
    if gate:
        return Verdict(gate), trust
    if payload["new_key_id"] in trust.keys or payload["new_key_id"] in trust.retired:
        return Verdict("CONFLICT"), trust
    updated = trust.clone()
    updated.keys[payload["new_key_id"]] = bytes.fromhex(payload["new_public_key"])
    updated.retired.add(payload["key_id"])
    updated.keys.pop(payload["key_id"], None)
    updated.control[payload["attestation_id"]] = canonical(payload)
    updated.watermark = payload["sequence"]
    return Verdict("ACCEPTED", True), updated


def apply_revocation(raw: bytes, trust: TrustRoot):
    payload, failed = _open_envelope(raw, trust)
    if failed:
        return failed, trust
    if payload["kind"] != "revocation":
        return Verdict("INVALID_SCHEMA"), trust
    known = trust.control.get(payload["attestation_id"])
    if known is not None:
        return (Verdict("IDEMPOTENT"), trust) if known == canonical(payload) else (Verdict("CONFLICT"), trust)
    target = trust.seen.get(payload["target_attestation_id"])
    if target is None or target["content_sha256"] != payload["target_content_sha256"]:
        return Verdict("CONFLICT"), trust
    gate = _sequence_gate(payload["sequence"], trust.watermark)
    if gate:
        return Verdict(gate), trust
    updated = trust.clone()
    updated.revoked.add(payload["target_attestation_id"])
    updated.control[payload["attestation_id"]] = canonical(payload)
    updated.watermark = payload["sequence"]
    return Verdict("ACCEPTED", True), updated


def export_consumer_cache(trust: TrustRoot) -> bytes:
    """In-process copy. These bytes are not a signed checkpoint."""
    body = {
        "authority_id": trust.authority_id,
        "keys": {key: value.hex() for key, value in sorted(trust.keys.items())},
        "retired": sorted(trust.retired),
        "revoked": sorted(trust.revoked),
        "seen": [
            {"attestation_id": key, **value}
            for key, value in sorted(trust.seen.items())
        ],
        "stream_id": trust.stream_id,
        "watermark": trust.watermark,
    }
    return canonical(body)


def restore_consumer_cache(raw: bytes) -> TrustRoot:
    payload, reason = parse_json(raw)
    if reason or not isinstance(payload, dict) or set(payload) != _CACHE_KEYS:
        raise ValueError(reason or "INVALID_SCHEMA")
    if any(name in payload for name in ("private_key", "private")):
        raise ValueError("PRIVATE_KEY_REJECTED")
    keys = {}
    for key_id, public in payload["keys"].items():
        if not _token(key_id):
            raise ValueError("INVALID_SCHEMA")
        raw_key = bytes.fromhex(public)
        if len(raw_key) != 32 or public != raw_key.hex():
            raise ValueError("INVALID_SCHEMA")
        keys[key_id] = raw_key
    trust = TrustRoot(payload["authority_id"], payload["stream_id"], keys, set(payload["retired"]), payload["watermark"])
    for row in payload["seen"]:
        trust.seen[row["attestation_id"]] = {
            "content_sha256": row["content_sha256"],
            "sequence": row["sequence"],
            "mission_id": row["mission_id"],
            "revision": row["revision"],
        }
    trust.revoked = set(payload["revoked"])
    return trust
