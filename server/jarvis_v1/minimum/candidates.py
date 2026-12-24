"""Best Verified Candidate Preservation (ATC01 §2) - department-neutral.

A candidate is "verified" when it passes its acceptance tests AND its independent oracle. The best verified candidate of a
(namespace, key) is preserved with code, hashes, attempt, results and a sealed preservation receipt, and is never
overwritten by a worse version. Preservation is NOT approval and NOT promotion: nothing here integrates, promotes or
marks anything as accepted; approval still needs a bound review (receipts.verify) and promotion an owner/VEGETA decision.

Any NEXUS department can use it: namespace = department or pipeline ("minimum-loop", "trading", "chart"), key = the
unit of work (mission id, artefact id). The loop uses namespace "minimum-loop".
"""
import hashlib
import hmac
import json
import re

from . import common

FIELDS = ("namespace", "key", "code_sha256", "attempt", "author", "impl_msg_id", "spec_sha256", "tests_sha256", "oracle_sha256",
          "tests_passed", "oracle_passed", "oracle_mismatches", "tests_failures", "test_result_sha256", "oracle_result_sha256")


def _dir(namespace):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,40}", namespace or ""):
        raise ValueError("namespace")
    return common.state_dir() / "candidates" / namespace


def _path(namespace, key):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}", key or ""):
        raise ValueError("key")
    return _dir(namespace) / (key + ".json")


def _key():
    from . import receipts
    return receipts._key()


def seal(record):
    body = {k: record.get(k) for k in FIELDS}
    body["code"] = record.get("code")
    msg = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return hmac.new(_key(), msg, hashlib.sha256).hexdigest()


def verified(rec):
    return bool(rec) and rec.get("tests_passed") is True and rec.get("oracle_passed") is True


def rank(rec):
    """Higher is better: oracle passed, tests passed, fewer hidden mismatches, fewer test failures."""
    rec = rec or {}
    return (1 if rec.get("oracle_passed") is True else 0, 1 if rec.get("tests_passed") is True else 0,
            -int(rec.get("oracle_mismatches") or 0), -int(rec.get("tests_failures") or 0))


def contract_key(mission_id, microtask_id=None, contract_sha256=None):
    """Preservation key. Single-child missions keep the historical mission id; a changed contract digest is a new key."""
    if contract_sha256 and microtask_id and not str(microtask_id).endswith("-T1"):
        return ("%s.%s" % (mission_id, microtask_id))[:80]
    if contract_sha256 and microtask_id and str(microtask_id).count("-") > 1:
        return ("%s.%s" % (mission_id, contract_sha256[:12]))[:80]
    return mission_id


def best(namespace, key):
    """The preserved best verified candidate, or None. A record whose seal or code hash does not match is ignored."""
    rec = common.read_json(_path(namespace, key), None)
    if not rec:
        return None
    if rec.get("seal") != seal(rec) or common.sha256_text(rec.get("code") or "") != rec.get("code_sha256"):
        return None
    return rec


def preserve(namespace, key, cand):
    """Preserve `cand` if it is verified and strictly better than the current best (or there is none).
    Returns (record_kept, changed). An equal or worse version never replaces the preserved one; it is only logged."""
    cand = dict(cand, namespace=namespace, key=key)
    cand["code_sha256"] = common.sha256_text(cand.get("code") or "")
    cur = best(namespace, key)
    log = _dir(namespace) / (key + ".history.jsonl")
    if not verified(cand):
        return cur, False
    if cur and rank(cand) <= rank(cur):
        if cand["code_sha256"] != cur["code_sha256"]:
            common.append_jsonl(log, {"at": common.now_iso(), "event": "NOT_REPLACED_EQUAL_OR_WORSE", "code_sha256": cand["code_sha256"],
                                      "attempt": cand.get("attempt"), "kept": cur["code_sha256"]})
        return cur, False
    cand["preserved_at"] = common.now_iso()
    cand["status"] = "PRESERVED_NOT_APPROVED"
    cand["contradictions"] = cand.get("contradictions") or []
    cand["seal"] = seal(cand)
    _path(namespace, key).parent.mkdir(parents=True, exist_ok=True)
    common.atomic_write_json(_path(namespace, key), cand)
    common.append_jsonl(log, {"at": common.now_iso(), "event": "PRESERVED", "code_sha256": cand["code_sha256"], "attempt": cand.get("attempt"),
                              "replaced": cur["code_sha256"] if cur else None})
    return cand, True


def is_regression(namespace, key, new):
    """True when a preserved verified candidate exists and `new` ranks below it."""
    cur = best(namespace, key)
    return bool(cur) and rank(new) < rank(cur)


_WORD = re.compile(r"[a-zA-Z0-9_àèéìòù']{4,}")


def contradictions(review, contract, evidence):
    """Review issues raised against a verified candidate, each paired with the contract rules it touches (keyword overlap).
    Every issue on code that satisfies the acceptance tests and the hidden oracle is recorded as contradicting the
    contract as encoded by both; the related rules let an arbiter check the claim."""
    rules = list((contract or {}).get("rules") or []) + list((contract or {}).get("algorithm") or [])
    out = []
    for it in (review or {}).get("issues") or []:
        text = " ".join(str(it.get(k, "")) for k in ("problem", "fix")) if isinstance(it, dict) else str(it)
        words = {w.lower() for w in _WORD.findall(text)}
        related = sorted(rules, key=lambda r: -len(words & {w.lower() for w in _WORD.findall(str(r))}))[:2]
        out.append({"issue": text[:300], "line": it.get("line") if isinstance(it, dict) else None, "related_rules": [str(r)[:200] for r in related],
                    "evidence": evidence})
    return out


def annotate(namespace, key, **fields):
    """Attach arbitration/contradiction notes to the preserved record (re-sealed). Never changes code or verdict."""
    cur = best(namespace, key)
    if not cur:
        return None
    for k, v in fields.items():
        if k in FIELDS or k in ("code", "seal", "status"):
            raise ValueError("protected field " + k)
        cur[k] = v
    cur["seal"] = seal(cur)
    common.atomic_write_json(_path(namespace, key), cur)
    return cur
