"""Skill Factory runtime binding (Desktop Accelerator, Block D).

Links the Skill Factory pilot components to the Jarvis runtime without
re-implementing them:

* the original pilot files are carried byte-for-byte in
  ``skill_factory_originals/`` and are loaded only after their SHA-256 matches
  the pin recorded here (the exact bytes that were hashed are the bytes that
  are executed, so there is no check/use gap);
* a pinned receipt is verified (pin, strict parse, schema, flags, verifier
  identity) and translated into an offline REVIEW_REQUIRED evidence record;
* a fixed staging package can be re-verified live through the original pinned
  verifier;
* evidence is preserved write-once and idempotently.

Nothing here grants execution, import or scientific authority: a verified
receipt is a structural/byte-integrity fact about a fixed snapshot. Every
public function returns a BLOCKED dict instead of raising.
"""
import hashlib
import json
import os
import re
import stat
import sys
import threading
import types
from pathlib import Path

ORIGINALS_DIR = Path(__file__).resolve().parent / "skill_factory_originals"
ORIGINAL_PINS = {
    "deterministic_skill_receipt.py": "d4438cc20690adf87b25108165ecdda75863615cc0d80d5168d3c4efc2cbae0a",
    "deterministic_skill_receipt_v2.py": "4fe09ca20a5bab44cac894ec2b33a26240fdc882aed563cf68b5ae81d83bff84",
    "skill_pilot_pinned.py": "895fa1ebdc9617c4bbffba9f7cc0543e0e37fa23aca16d92f2b14458f68e1f56",
    "verify_bytes.py": "358fafc5565d8e6ec3c0e0ae9597d7b4409b2ea7a5aa451eae0774fc1512beb1",
}
MODULE_ORDER = ("deterministic_skill_receipt", "deterministic_skill_receipt_v2", "skill_pilot_pinned")
MAX_RECEIPT_BYTES = 500_000
AUTHORITY_FLAGS = ("execution_authorized", "import_authorized", "independent_review", "scientific_validation")
_HEX64 = re.compile(r"[a-f0-9]{64}")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")

_lock = threading.Lock()
_modules = None


class SkillRuntimeBlocked(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _blocked(reason):
    return {"status": "BLOCKED", "reason": reason, "execution_authorized": False,
            "import_authorized": False, "independent_review": False, "scientific_validation": False}


def _read_regular(path, limit):
    p = Path(path)
    try:
        st = p.lstat()
    except OSError:
        raise SkillRuntimeBlocked("SAFE_READ")
    if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1
            or getattr(st, "st_file_attributes", 0) & 1024 or st.st_size > limit):
        raise SkillRuntimeBlocked("SAFE_READ")
    with p.open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise SkillRuntimeBlocked("SAFE_READ")
    return data


def load_originals():
    """Load the pinned original modules. Fail closed on any pin mismatch."""
    global _modules
    with _lock:
        if _modules is not None:
            return _modules
        raw_by_name = {}
        for name, pin in ORIGINAL_PINS.items():
            raw = _read_regular(ORIGINALS_DIR / name, 65536)
            if hashlib.sha256(raw).hexdigest() != pin:
                raise SkillRuntimeBlocked("ORIGINAL_PIN:" + name)
            raw_by_name[name] = raw
        loaded = {}
        for mod in MODULE_ORDER:
            module = types.ModuleType(mod)
            module.__file__ = str(ORIGINALS_DIR / (mod + ".py"))
            sys.modules[mod] = module  # the v2 original imports the first by name
            exec(compile(raw_by_name[mod + ".py"], module.__file__, "exec"), module.__dict__)
            loaded[mod] = module
        _modules = loaded
        return _modules


def _unique_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate key")
        out[key] = value
    return out


def _reject_constant(_value):
    raise ValueError("nonfinite")


def verify_receipt_bytes(raw, receipt_pin, verifier_pin=None):
    """Verify a pinned qualification receipt. Never raises."""
    try:
        if verifier_pin is None:
            verifier_pin = load_originals()["skill_pilot_pinned"].VERIFIER_PIN
        if not isinstance(receipt_pin, str) or not _HEX64.fullmatch(receipt_pin):
            return _blocked("RECEIPT_PIN_FORMAT")
        if not isinstance(raw, bytes) or len(raw) > MAX_RECEIPT_BYTES:
            return _blocked("RECEIPT_LIMIT")
        if hashlib.sha256(raw).hexdigest() != receipt_pin:
            return _blocked("RECEIPT_PIN")
        try:
            doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_pairs,
                             parse_constant=_reject_constant)
        except (ValueError, UnicodeError, RecursionError):
            return _blocked("RECEIPT_PARSE")
        if not isinstance(doc, dict):
            return _blocked("RECEIPT_SCHEMA")
        cases = doc.get("cases")
        passed, total, payload = doc.get("passed"), doc.get("total"), doc.get("payload_bytes")
        if (not isinstance(cases, list) or not cases or type(passed) is not int
                or type(total) is not int or type(payload) is not int or payload < 0):
            return _blocked("RECEIPT_SCHEMA")
        if passed != total or total != len(cases):
            return _blocked("RECEIPT_COUNTS")
        names = set()
        for case in cases:
            if not isinstance(case, dict) or not isinstance(case.get("case"), str) or case["case"] in names:
                return _blocked("RECEIPT_CASE")
            names.add(case["case"])
            if case.get("matched") is not True:
                return _blocked("RECEIPT_CASE_UNMATCHED")
            result = case.get("result")
            if (not isinstance(result, dict) or result.get("status") not in ("PASS", "FAIL")
                    or not isinstance(result.get("reason"), str)):
                return _blocked("RECEIPT_CASE")
            if result.get("verifier_sha256") != verifier_pin:
                return _blocked("RECEIPT_VERIFIER")
            if any(result.get(flag) is not False for flag in AUTHORITY_FLAGS):
                return _blocked("RECEIPT_AUTHORITY_FLAG")
        return {"status": "RECEIPT_VERIFIED", "reason": "BYTE_INTEGRITY_ONLY", "receipt_sha256": receipt_pin,
                "cases_passed": passed, "cases_total": total, "payload_bytes": payload,
                "verifier_sha256": verifier_pin, "execution_authorized": False,
                "import_authorized": False, "independent_review": False, "scientific_validation": False}
    except SkillRuntimeBlocked as exc:
        return _blocked(exc.reason)
    except Exception:
        return _blocked("VERIFICATION_ERROR")


def translate(verified, source_name):
    """Offline REVIEW_REQUIRED record. Deterministic: no timestamps."""
    return {"skill": "skill_factory_pinned_receipt", "receipt_file": source_name,
            "receipt_sha256": verified["receipt_sha256"], "translation_completed": True,
            "decision": "REVIEW_REQUIRED", "confidence": "UNKNOWN", "independent_review": False,
            "order_authorized": False, "import_authorized": False, "execution_authorized": False,
            "receipt_integrity_verified": True, "runtime_dispatch_qualified": False,
            "summary": {"cases_passed": verified["cases_passed"], "cases_total": verified["cases_total"],
                        "payload_bytes": verified["payload_bytes"],
                        "verifier_sha256": verified["verifier_sha256"]},
            "unresolved_issues": ["BYTE_INTEGRITY_ONLY", "SEMANTIC_REVIEW_PENDING",
                                  "RUNTIME_DISPATCH_NOT_QUALIFIED"]}


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _write_once(path, data):
    """Create the file or accept an identical existing one. Never overwrite."""
    try:
        with open(path, "xb") as handle:
            handle.write(data)
        return "CREATED"
    except FileExistsError:
        try:
            if _read_regular(path, MAX_RECEIPT_BYTES) == data:
                return "PRESENT_IDENTICAL"
        except SkillRuntimeBlocked:
            pass
        raise SkillRuntimeBlocked("EVIDENCE_CONFLICT")


def preserve_evidence(evidence_dir, raw, translation):
    base = Path(evidence_dir)
    os.makedirs(base, exist_ok=True)
    if base.is_symlink() or getattr(base.lstat(), "st_file_attributes", 0) & 1024:
        raise SkillRuntimeBlocked("EVIDENCE_DIR")
    digest = translation["receipt_sha256"]
    files = {}
    for suffix, data in ((".receipt.json", raw), (".translation.json", _canonical(translation))):
        target = base / (digest + suffix)
        files[str(target)] = _write_once(target, data)
    return files


def verify_receipt_file(path, receipt_pin, evidence_dir=None):
    """Read, verify, translate and (optionally) preserve. Never raises."""
    try:
        raw = _read_regular(path, MAX_RECEIPT_BYTES)
        verified = verify_receipt_bytes(raw, receipt_pin)
        if verified["status"] != "RECEIPT_VERIFIED":
            return verified
        translation = translate(verified, Path(path).name)
        out = dict(verified)
        out["translation"] = translation
        if evidence_dir is not None:
            out["evidence_files"] = preserve_evidence(evidence_dir, raw, translation)
        return out
    except SkillRuntimeBlocked as exc:
        return _blocked(exc.reason)
    except Exception:
        return _blocked("VERIFICATION_ERROR")


def reverify_staging(root, manifest_name, manifest_pin, allowed):
    """Re-run the original pinned verifier on a fixed staging package."""
    try:
        pinned = load_originals()["skill_pilot_pinned"]
        base = Path(root)
        if base.is_symlink() or getattr(base.lstat(), "st_file_attributes", 0) & 1024:
            return _blocked("SAFE_READ")
        names = tuple(allowed)
        if (not names or len(names) > 32 or any(
                not isinstance(n, str) or not _NAME.fullmatch(n) or ".." in n for n in names)):
            return _blocked("NAME")
        if not isinstance(manifest_name, str) or not _NAME.fullmatch(manifest_name) or ".." in manifest_name:
            return _blocked("NAME")
        verifier_bytes = _read_regular(ORIGINALS_DIR / "verify_bytes.py", 65536)
        manifest = _read_regular(base / manifest_name, 65536)
        payloads = {n: _read_regular(base / n, 200000) for n in names}
        result = pinned.qualify(verifier_bytes, manifest, manifest_pin, names, payloads)
        if any(result.get(flag) is not False for flag in AUTHORITY_FLAGS):
            return _blocked("VERIFIER_AUTHORITY_FLAG")
        return result
    except SkillRuntimeBlocked as exc:
        return _blocked(exc.reason)
    except Exception:
        return _blocked("VERIFICATION_ERROR")


def verify_artifact_with_worker(root, relative, digest, keys):
    """Original v2 path: digest-pinned artifact checked by the canonical worker."""
    try:
        v2 = load_originals()["deterministic_skill_receipt_v2"]
        server = str(Path(__file__).resolve().parents[1])
        orch = os.path.join(server, "orchestrator_v1")
        if orch not in sys.path:
            sys.path.insert(0, orch)
        from core import deterministic_worker  # noqa: WPS433
        return v2.verify_pinned_skill(deterministic_worker, root, relative, digest, keys)
    except SkillRuntimeBlocked as exc:
        return _blocked(exc.reason)
    except Exception:
        return _blocked("VERIFICATION_ERROR")
