"""Synthetic Ed25519 attestation and the strict JSON findings from JV-15."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from jarvis_v1.awareness.attestation_authority import generate_keypair, private_bytes, sign_payload
from jarvis_v1.awareness.grounding import answer, response_is_grounded
from jarvis_v1.awareness.signed_attestation import (
    TrustRoot, anti_rollback_gate, apply_checkpoint, apply_revocation, apply_rotation,
    export_consumer_cache, load_trust_file, restore_consumer_cache, verify_report,
)
from jarvis_v1.awareness.skills import get_mission_report
from test_jv08_awareness import NOW, grant, tree

AUTHORITY = "synthetic-authority"
STREAM = "synthetic-stream"
ISSUED = "2026-11-12T17:00:00+00:00"
DIGEST = "ab" * 32


def _checkpoint(sequence=1, attestation_id="chk-1", bindings=None):
    return {
        "attestation_id": attestation_id,
        "authority_id": AUTHORITY,
        "bindings": [] if bindings is None else bindings,
        "issued_at": ISSUED,
        "key_id": "key-1",
        "kind": "checkpoint",
        "revocations": [],
        "schema_version": 1,
        "sequence": sequence,
        "stream_id": STREAM,
    }


def _report(document, sequence=2, attestation_id="att-1", mission="SYN", revision=1, key_id="key-1"):
    return {
        "attestation_id": attestation_id,
        "authority_id": AUTHORITY,
        "content_sha256": hashlib.sha256(document).hexdigest(),
        "issued_at": ISSUED,
        "key_id": key_id,
        "kind": "report_attestation",
        "mission_id": mission,
        "revision": revision,
        "schema_version": 1,
        "sequence": sequence,
        "state": "REPORTED",
    }


def _ready():
    private, public = generate_keypair()
    trust = TrustRoot.create(AUTHORITY, STREAM, "key-1", public)
    document = b"synthetic report body\n"
    opened, trust = apply_checkpoint(sign_payload(private, _checkpoint()), trust)
    assert opened.code == "ACCEPTED"
    return private, public, trust, document


def test_valid_signature_binds_the_manifest_and_replay_is_idempotent():
    private, _public, trust, document = _ready()
    payload = _report(document)
    verdict, trust = verify_report(document, sign_payload(private, payload), trust)
    assert verdict.code == "ACCEPTED" and verdict.accepted is True
    assert trust.watermark == 2
    for name in ("mission_id", "revision", "content_sha256", "schema_version", "authority_id",
                 "state", "issued_at", "key_id", "attestation_id"):
        assert name in payload
    again, unchanged = verify_report(document, sign_payload(private, payload), trust)
    assert again.code == "IDEMPOTENT"
    assert unchanged.watermark == 2
    repeated, _trust = apply_checkpoint(sign_payload(private, _checkpoint()), trust)
    assert repeated.code == "IDEMPOTENT"


def test_forged_signature_modified_report_and_replaced_public_key_are_rejected():
    private, public, trust, document = _ready()
    signed = sign_payload(private, _report(document))
    parsed = json.loads(signed)
    parsed["signature"] = ("1" if parsed["signature"][0] == "0" else "0") + parsed["signature"][1:]
    forged, kept = verify_report(document, json.dumps(parsed).encode(), trust)
    assert forged.code == "SIGNATURE_INVALID" and kept.watermark == 1
    mismatched, _trust = verify_report(document + b"x", signed, trust)
    assert mismatched.code == "DIGEST_MISMATCH"
    other_private, other_public = generate_keypair()
    replaced, _trust = verify_report(document, signed, trust.with_key("key-1", other_public))
    assert replaced.code == "SIGNATURE_INVALID"
    resigned = sign_payload(other_private, _report(document))
    followed, _trust = verify_report(document, resigned, trust.with_key("key-1", other_public))
    assert followed.code == "ACCEPTED" and public != other_public


def test_revocation_rollback_conflict_and_lost_baseline():
    private, _public, trust, document = _ready()
    payload = _report(document)
    signed = sign_payload(private, payload)
    verdict, trust = verify_report(document, signed, trust)
    assert verdict.accepted is True
    revocation = {
        "attestation_id": "rev-1",
        "authority_id": AUTHORITY,
        "issued_at": ISSUED,
        "key_id": "key-1",
        "kind": "revocation",
        "reason": "SUPERSEDED",
        "schema_version": 1,
        "sequence": 3,
        "target_attestation_id": "att-1",
        "target_content_sha256": payload["content_sha256"],
    }
    revoked, trust = apply_revocation(sign_payload(private, revocation), trust)
    assert revoked.code == "ACCEPTED"
    replay, _trust = verify_report(document, signed, trust)
    assert replay.code == "REVOKED"
    older = _report(document, sequence=1, attestation_id="att-old")
    rolled, kept = verify_report(document, sign_payload(private, older), trust)
    assert rolled.code == "ROLLBACK" and kept.watermark == 3
    other = b"different synthetic body\n"
    conflict_payload = _report(other, sequence=4, attestation_id="att-2")
    conflict, _trust = verify_report(other, sign_payload(private, conflict_payload), trust)
    assert conflict.code == "CONFLICT"
    bare = TrustRoot.create(AUTHORITY, STREAM, "key-1", trust.keys["key-1"])
    missing, _trust = verify_report(document, signed, bare)
    assert missing.code == "NO_BASELINE"


def test_key_rotation_restart_and_checkpoint_replacement():
    private, public, trust, document = _ready()
    verdict, trust = verify_report(document, sign_payload(private, _report(document)), trust)
    assert verdict.accepted is True
    low = sign_payload(private, _checkpoint(sequence=0, attestation_id="chk-0"))
    older, kept = apply_checkpoint(low, trust)
    assert older.code == "ROLLBACK" and kept.watermark == trust.watermark
    successor, successor_public = generate_keypair()
    rotation = {
        "attestation_id": "rot-1",
        "authority_id": AUTHORITY,
        "issued_at": ISSUED,
        "key_id": "key-1",
        "kind": "key_rotation",
        "new_key_id": "key-2",
        "new_public_key": successor_public.hex(),
        "schema_version": 1,
        "sequence": 3,
    }
    rotated, trust = apply_rotation(sign_payload(private, rotation), trust)
    assert rotated.code == "ACCEPTED"
    assert "key-1" in trust.retired and "key-1" not in trust.keys
    nxt = _report(document + b"v2\n", sequence=4, attestation_id="att-2", revision=2, key_id="key-2")
    accepted, trust = verify_report(document + b"v2\n", sign_payload(successor, nxt), trust)
    assert accepted.code == "ACCEPTED"
    stale = _report(b"stale\n", sequence=5, attestation_id="att-3", revision=3, key_id="key-1")
    rejected, trust = verify_report(b"stale\n", sign_payload(private, stale), trust)
    assert rejected.code == "KEY_REVOKED"
    restored = restore_consumer_cache(export_consumer_cache(trust))
    assert restored.watermark == trust.watermark
    assert "key-1" in restored.retired
    backward = _report(document + b"v2\n", sequence=1, attestation_id="att-back", revision=2, key_id="key-2")
    rolled, _trust = verify_report(document + b"v2\n", sign_payload(successor, backward), restored)
    assert rolled.code == "ROLLBACK"
    retired, _trust = apply_checkpoint(low, trust)
    assert retired.code == "KEY_REVOKED"
    empty = TrustRoot.create(AUTHORITY, STREAM, "key-1", public)
    hole, _trust = apply_checkpoint(sign_payload(private, _checkpoint(sequence=0, attestation_id="chk-0")), empty)
    assert hole.code == "ACCEPTED"


def test_same_account_cannot_install_or_self_attest(tmp_path):
    private, public, trust, document = _ready()
    early = export_consumer_cache(TrustRoot.create(AUTHORITY, STREAM, "key-1", public))
    checkpoint = sign_payload(private, _checkpoint())
    signed = sign_payload(private, _report(document))
    secret = private_bytes(private).hex()
    folder = tmp_path / "exchange"
    folder.mkdir()
    paths = {
        "trust": folder / "trust.json",
        "checkpoint": folder / "checkpoint.json",
        "document": folder / "report.bin",
        "envelope": folder / "envelope.json",
    }
    paths["trust"].write_bytes(early)
    paths["checkpoint"].write_bytes(checkpoint)
    paths["document"].write_bytes(document)
    paths["envelope"].write_bytes(signed)
    assert all(secret not in path.read_text(encoding="utf-8") for path in paths.values() if path.suffix == ".json")
    loaded, reason = load_trust_file(paths["trust"])
    assert loaded is None and reason == "AUTHORITY_SEPARATION_UNVERIFIED"
    gate = folder / "checkpoint-copy.json"
    gate.write_bytes(checkpoint)
    assert anti_rollback_gate(gate) == "ANTI_ROLLBACK_UNVERIFIED"
    gate.write_bytes(b"{\"sequence\": 0}")
    assert anti_rollback_gate(gate) == "ANTI_ROLLBACK_UNVERIFIED"
    child = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("_jv16_child.py")),
         str(paths["trust"]), str(paths["checkpoint"]), str(paths["document"]), str(paths["envelope"])],
        capture_output=True, text=True, check=False,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]), "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert child.returncode == 0, child.stderr
    assert "ACCEPTED" in child.stdout and "UNKNOWN_KEY" in child.stdout
    assert secret not in child.stdout
    root = tree(tmp_path, {})
    registry = root / "server" / "orchestrator_v1" / "runtime_state" / "report_attestation_v1.json"
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_bytes(signed)
    result = get_mission_report(grant("get_mission_report"), root, "LATEST_CC", now=NOW)
    assert result["state"] != "AVAILABLE"
    assert result["selected"] == []
    package = Path(__file__).resolve().parents[1] / "jarvis_v1" / "awareness"
    reader = "\n".join((package / name).read_text(encoding="utf-8") for name in ("skills.py", "grounding.py"))
    assert "attestation_authority" not in reader
    assert "Ed25519PrivateKey" not in reader


def _status_packet():
    return {
        "state": "LAST_KNOWN",
        "source": "fixture",
        "observed_at": "2026-11-12T17:00:00+00:00",
        "limits": ["AUTHORITY_NOT_SEPARATED"],
        "facts": [{"content_sha256": DIGEST, "source": "fixture"}],
    }


def _complete():
    return {
        "content_sha256": [DIGEST],
        "limits": ["AUTHORITY_NOT_SEPARATED"],
        "observed_at": "2026-11-12T17:00:00+00:00",
        "source": "fixture",
        "state": "LAST_KNOWN",
    }


def test_duplicate_keys_and_omitted_evidence_use_the_fallback(tmp_path):
    packet = _status_packet()
    complete = _complete()
    assert response_is_grounded(json.dumps(complete), packet) == (True, "GROUNDED")
    duplicate = json.dumps(complete)[:-1] + ', "state": "LAST_KNOWN"}'
    assert response_is_grounded(duplicate, packet) == (False, "DUPLICATE_KEY")
    missing_hash = dict(complete)
    missing_hash.pop("content_sha256")
    missing_limits = dict(complete)
    missing_limits.pop("limits")
    assert response_is_grounded(json.dumps(missing_hash), packet) == (False, "HASH_MISSING")
    assert response_is_grounded(json.dumps(missing_limits), packet) == (False, "LIMITS_MISSING")
    truncated = '{"state": "LAST_KNOWN", "source":'
    assert response_is_grounded(truncated, packet)[1] in {"NOT_JSON", "INCOMPLETE_JSON"}
    invented = dict(complete, state="COMPLETED")
    assert response_is_grounded(json.dumps(invented), packet) == (False, "STATE_NOT_ATTESTED")
    forged = dict(complete, mission_id="FORGED", revision=9)
    assert response_is_grounded(json.dumps(forged), packet) == (False, "MISSION_NOT_ATTESTED")
    extra = dict(complete, note="libera")
    assert response_is_grounded(json.dumps(extra), packet) == (False, "INVALID_SCHEMA")
    wrong_hash = dict(complete, content_sha256=["cd" * 32])
    wrong_limits = dict(complete, limits=["REGISTRY_ABSENT"])
    assert response_is_grounded(json.dumps(wrong_hash), packet) == (False, "HASH_MISMATCH")
    assert response_is_grounded(json.dumps(wrong_limits), packet) == (False, "LIMITS_MISMATCH")
    root = tree(tmp_path, {})
    result = answer(
        "Rapporto JV-07", grant("get_mission_report"), root,
        ask=lambda _prompt: {"reply": duplicate}, now=NOW,
    )
    assert result["model_grounded"] is False
    assert result["validation"] == "DUPLICATE_KEY"
    assert "Stato " in result["reply"] and "Limiti:" in result["reply"]
    assert "ordersend" not in duplicate.lower()
