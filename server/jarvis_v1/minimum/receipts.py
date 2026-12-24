"""Attempt-bound execution receipts (MINIMUM-AUTONOMY-02, Execution Integrity P0).

A receipt binds: mission, microtask, catalog spec digest, acceptance-test digest, oracle digest, attempt number, author
identity, implementation message + code digest, confined-test digest, independent-oracle digest, reviewer identity,
review message + verdict, claim token digest. It is MAC-ed with a key that lives only in the loop state directory, which
generated code cannot read (AppContainer denies it; measured by qualify()). verify() rejects anything stale, altered, or
belonging to another attempt/claim, and refuses author == reviewer. This is integrity inside one machine, not a signature
a third party can verify (open finding MA2-F01: external anchor)."""
import hashlib
import hmac
import json
import os
import secrets

from . import common

FIELDS = ("mission_id", "microtask_id", "spec_sha256", "tests_sha256", "oracle_sha256", "attempt", "author", "impl_msg_id",
          "code_sha256", "test_result_sha256", "oracle_result_sha256", "reviewer", "review_msg_id", "review_verdict",
          "claim_token_sha256", "issued_at")
_HEX64 = set("0123456789abcdef")


class ReceiptRejected(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _key():
    p = common.state_dir() / "receipt_key.bin"
    if not p.exists():
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(secrets.token_bytes(32))
        try:
            os.link(tmp, p)                      # publish atomically; a concurrent creator keeps the first key
        except FileExistsError:
            pass
        finally:
            tmp.unlink(missing_ok=True)
    k = p.read_bytes()
    if len(k) != 32:
        raise ReceiptRejected("KEY_INVALID")
    return k


def digest(obj):
    raw = obj if isinstance(obj, (bytes, bytearray)) else json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def local_mac(obj):
    """HMAC of a canonical JSON object with the state-dir receipt key. Local integrity, not an external signature."""
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(_key(), raw, hashlib.sha256).hexdigest()


def verify_local_mac(obj, mac):
    if not _is_hex64(mac):
        raise ReceiptRejected("MAC_FORMAT")
    if not hmac.compare_digest(local_mac(obj), mac):
        raise ReceiptRejected("MAC_MISMATCH")
    return True


def _canon(body):
    return json.dumps({k: body[k] for k in FIELDS}, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def issue(**kw):
    body = {k: kw[k] for k in FIELDS if k != "issued_at"}
    body["issued_at"] = common.now_iso()
    if body["author"] == body["reviewer"]:
        raise ReceiptRejected("SELF_APPROVAL")
    if body["review_verdict"] != "APPROVE":
        raise ReceiptRejected("NOT_APPROVED")
    body["mac"] = hmac.new(_key(), _canon(body), hashlib.sha256).hexdigest()
    return body


def _is_hex64(v):
    return isinstance(v, str) and len(v) == 64 and set(v) <= _HEX64


QUAL_FIELDS = ("qualifier", "verdict", "oid", "artifact_sha256", "contract_sha256", "attempt",
               "claim_token_sha256", "report_sha256", "controls_digest")


def verify_qualification(rec):
    """Local MAC check for a qualification record. A MAC is not an authenticated VEGETA transport."""
    if not isinstance(rec, dict) or not _is_hex64(rec.get("mac")):
        raise ReceiptRejected("QUAL_MAC_FORMAT")
    body = {k: rec.get(k) for k in QUAL_FIELDS}
    good = hmac.new(_key(), json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(good, rec["mac"]):
        raise ReceiptRejected("QUAL_MAC_MISMATCH")
    return True


def verify(receipt, *, expected):
    """expected: the CURRENT values recomputed by the caller (never taken from the receipt). Raises ReceiptRejected."""
    if not isinstance(receipt, dict) or set(receipt) != set(FIELDS) | {"mac"}:
        raise ReceiptRejected("SHAPE")
    if not _is_hex64(receipt.get("mac")):
        raise ReceiptRejected("MAC_FORMAT")
    for k in ("spec_sha256", "tests_sha256", "oracle_sha256", "code_sha256", "test_result_sha256", "oracle_result_sha256", "claim_token_sha256"):
        if not _is_hex64(receipt.get(k)):
            raise ReceiptRejected("DIGEST_FORMAT:" + k)
    if type(receipt.get("attempt")) is not int or receipt["attempt"] < 1:
        raise ReceiptRejected("ATTEMPT_FORMAT")
    good = hmac.new(_key(), _canon(receipt), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(good, receipt["mac"]):
        raise ReceiptRejected("MAC_MISMATCH")
    if receipt["author"] == receipt["reviewer"]:
        raise ReceiptRejected("SELF_APPROVAL")
    if receipt["review_verdict"] != "APPROVE":
        raise ReceiptRejected("NOT_APPROVED")
    for k, v in expected.items():
        if k not in FIELDS:
            raise ReceiptRejected("EXPECTED_UNKNOWN_FIELD:" + k)
        if receipt[k] != v:
            raise ReceiptRejected("MISMATCH:" + k)
    return True
