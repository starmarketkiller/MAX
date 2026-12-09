"""Second process. It receives public material only and cannot extend the trust."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from jarvis_v1.awareness.attestation_authority import generate_keypair, sign_payload
from jarvis_v1.awareness.signed_attestation import apply_checkpoint, restore_consumer_cache, verify_report


def main() -> None:
    trust_path, checkpoint_path, document_path, envelope_path = sys.argv[1:]
    trust = restore_consumer_cache(Path(trust_path).read_bytes())
    verdict, trust = apply_checkpoint(Path(checkpoint_path).read_bytes(), trust)
    if verdict.code != "ACCEPTED":
        raise SystemExit(verdict.code)
    document = Path(document_path).read_bytes()
    verdict, trust = verify_report(document, Path(envelope_path).read_bytes(), trust)
    if verdict.code != "ACCEPTED":
        raise SystemExit(verdict.code)
    payload = json.loads(Path(envelope_path).read_text(encoding="utf-8"))["payload"]
    payload["attestation_id"] = "att-self"
    payload["key_id"] = "key-self"
    payload["sequence"] = trust.watermark + 1
    _private, _public = generate_keypair()
    forged = sign_payload(_private, payload)
    verdict, _trust = verify_report(document, forged, trust)
    if verdict.code != "UNKNOWN_KEY":
        raise SystemExit(verdict.code)
    print("ACCEPTED")
    print("UNKNOWN_KEY")


if __name__ == "__main__":
    main()
