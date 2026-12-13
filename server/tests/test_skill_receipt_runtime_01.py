"""Skill Factory runtime binding: pinned originals, receipt verification, evidence."""
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
import jarvis_v1.service  # noqa: F401,E402  (puts the orchestrator core on sys.path)
from jarvis_v1 import skill_receipt_runtime as rt  # noqa: E402

FIXTURE = SERVER / "tests" / "fixtures" / "skill_factory" / "SKILL_PINNED_ACTUAL_V2_RECEIPT.json"
RECEIPT_PIN = "f092ccaae52a9b07f17d9f603d24ddff523f9c2e2cc8a04d13934636243b0bb5"
VERIFIER_PIN = "358fafc5565d8e6ec3c0e0ae9597d7b4409b2ea7a5aa451eae0774fc1512beb1"
REAL_STAGING = Path(r"C:\Users\User\ClaudeWork\NEXUS-RESEARCH\REAL_LIFE_INTAKE_PILOT_01_V2")
REAL_MANIFEST_PIN = "1e9988e760d810440c14dc40167e8931be20c77e258b500cf058eb625b45a062"
FLAGS = rt.AUTHORITY_FLAGS


def sha(data):
    return hashlib.sha256(data).hexdigest()


def mutate(fn):
    doc = json.loads(FIXTURE.read_bytes())
    fn(doc)
    raw = json.dumps(doc).encode("utf-8")
    return raw, sha(raw)


def assert_no_authority(result):
    for flag in FLAGS:
        assert result.get(flag) is False, flag


# ---------------------------------------------------------------- originals
def test_fixture_is_the_recorded_receipt():
    assert sha(FIXTURE.read_bytes()) == RECEIPT_PIN


def test_originals_load_and_expose_pinned_verifier():
    mods = rt.load_originals()
    assert mods["skill_pilot_pinned"].VERIFIER_PIN == VERIFIER_PIN
    assert callable(mods["deterministic_skill_receipt_v2"].verify_pinned_skill)


def test_originals_are_byte_identical_to_their_pins():
    for name, pin in rt.ORIGINAL_PINS.items():
        assert sha((rt.ORIGINALS_DIR / name).read_bytes()) == pin, name


@pytest.mark.parametrize("name", sorted(rt.ORIGINAL_PINS))
def test_tampered_original_is_refused(tmp_path, monkeypatch, name):
    fake = tmp_path / "orig"
    shutil.copytree(rt.ORIGINALS_DIR, fake)
    (fake / name).write_bytes((fake / name).read_bytes() + b"\n# x\n")
    monkeypatch.setattr(rt, "ORIGINALS_DIR", fake)
    monkeypatch.setattr(rt, "_modules", None)
    with pytest.raises(rt.SkillRuntimeBlocked) as exc:
        rt.load_originals()
    assert exc.value.reason == "ORIGINAL_PIN:" + name


def test_tampered_original_makes_public_calls_blocked_not_raising(tmp_path, monkeypatch):
    fake = tmp_path / "orig"
    shutil.copytree(rt.ORIGINALS_DIR, fake)
    (fake / "skill_pilot_pinned.py").write_bytes(b"VERIFIER_PIN='0'\n")
    monkeypatch.setattr(rt, "ORIGINALS_DIR", fake)
    monkeypatch.setattr(rt, "_modules", None)
    out = rt.verify_receipt_file(FIXTURE, RECEIPT_PIN)
    assert out["status"] == "BLOCKED" and out["reason"].startswith("ORIGINAL_PIN")
    assert_no_authority(out)


# ----------------------------------------------------------------- receipt
def test_real_receipt_verifies_without_authority():
    out = rt.verify_receipt_bytes(FIXTURE.read_bytes(), RECEIPT_PIN)
    assert out["status"] == "RECEIPT_VERIFIED" and out["reason"] == "BYTE_INTEGRITY_ONLY"
    assert (out["cases_passed"], out["cases_total"], out["payload_bytes"]) == (12, 12, 124013)
    assert_no_authority(out)


def test_wrong_pin_and_bad_pin_format_and_limits():
    raw = FIXTURE.read_bytes()
    assert rt.verify_receipt_bytes(raw, "0" * 64)["reason"] == "RECEIPT_PIN"
    assert rt.verify_receipt_bytes(raw, "ZZ")["reason"] == "RECEIPT_PIN_FORMAT"
    assert rt.verify_receipt_bytes(raw, None)["reason"] == "RECEIPT_PIN_FORMAT"
    assert rt.verify_receipt_bytes(str(raw), RECEIPT_PIN)["reason"] == "RECEIPT_LIMIT"
    big = b" " * (rt.MAX_RECEIPT_BYTES + 1)
    assert rt.verify_receipt_bytes(big, sha(big))["reason"] == "RECEIPT_LIMIT"


def _first_result(doc):
    return doc["cases"][0]["result"]


NEGATIVES = {
    "passed_ne_total": (lambda d: d.__setitem__("passed", 11), "RECEIPT_COUNTS"),
    "total_ne_cases": (lambda d: (d.__setitem__("passed", 13), d.__setitem__("total", 13)), "RECEIPT_COUNTS"),
    "bool_as_int": (lambda d: (d.__setitem__("passed", True), d.__setitem__("total", True)), "RECEIPT_SCHEMA"),
    "negative_payload": (lambda d: d.__setitem__("payload_bytes", -1), "RECEIPT_SCHEMA"),
    "empty_cases": (lambda d: d.__setitem__("cases", []), "RECEIPT_SCHEMA"),
    "case_unmatched": (lambda d: d["cases"][3].__setitem__("matched", False), "RECEIPT_CASE_UNMATCHED"),
    "matched_truthy_not_true": (lambda d: d["cases"][3].__setitem__("matched", 1), "RECEIPT_CASE_UNMATCHED"),
    "duplicate_case_name": (lambda d: d["cases"][1].__setitem__("case", d["cases"][0]["case"]), "RECEIPT_CASE"),
    "result_not_dict": (lambda d: d["cases"][0].__setitem__("result", []), "RECEIPT_CASE"),
    "status_unknown": (lambda d: _first_result(d).__setitem__("status", "OK"), "RECEIPT_CASE"),
    "verifier_other": (lambda d: _first_result(d).__setitem__("verifier_sha256", "0" * 64), "RECEIPT_VERIFIER"),
    "exec_authorized": (lambda d: _first_result(d).__setitem__("execution_authorized", True), "RECEIPT_AUTHORITY_FLAG"),
    "import_authorized": (lambda d: _first_result(d).__setitem__("import_authorized", True), "RECEIPT_AUTHORITY_FLAG"),
    "independent_review": (lambda d: _first_result(d).__setitem__("independent_review", True), "RECEIPT_AUTHORITY_FLAG"),
    "scientific_validation": (lambda d: _first_result(d).__setitem__("scientific_validation", True), "RECEIPT_AUTHORITY_FLAG"),
    "flag_missing": (lambda d: _first_result(d).pop("scientific_validation"), "RECEIPT_AUTHORITY_FLAG"),
    "flag_truthy_string": (lambda d: _first_result(d).__setitem__("import_authorized", "false"), "RECEIPT_AUTHORITY_FLAG"),
}


@pytest.mark.parametrize("name", sorted(NEGATIVES))
def test_pinned_but_semantically_forged_receipt_is_refused(name):
    fn, reason = NEGATIVES[name]
    raw, pin = mutate(fn)
    out = rt.verify_receipt_bytes(raw, pin)
    assert out["status"] == "BLOCKED" and out["reason"] == reason, out
    assert_no_authority(out)


@pytest.mark.parametrize("raw,reason", [
    (b'{"passed":12,"passed":12}', "RECEIPT_PARSE"),
    (b'{"passed":NaN}', "RECEIPT_PARSE"),
    (b"not json", "RECEIPT_PARSE"),
    (b"\xff\xfe\x00", "RECEIPT_PARSE"),
    (b"[]", "RECEIPT_SCHEMA"),
    (b"null", "RECEIPT_SCHEMA"),
])
def test_unparseable_receipts_are_refused_even_when_pinned(raw, reason):
    assert rt.verify_receipt_bytes(raw, sha(raw))["reason"] == reason


def test_one_flipped_bit_is_a_pin_failure():
    raw = bytearray(FIXTURE.read_bytes())
    raw[10] ^= 1
    assert rt.verify_receipt_bytes(bytes(raw), RECEIPT_PIN)["reason"] == "RECEIPT_PIN"


# ------------------------------------------------------------- translation
def test_translation_is_review_required_unknown_and_deterministic():
    verified = rt.verify_receipt_bytes(FIXTURE.read_bytes(), RECEIPT_PIN)
    a = rt.translate(verified, FIXTURE.name)
    b = rt.translate(verified, FIXTURE.name)
    assert a == b
    assert a["decision"] == "REVIEW_REQUIRED" and a["confidence"] == "UNKNOWN"
    assert a["independent_review"] is False and a["import_authorized"] is False
    assert a["execution_authorized"] is False and a["order_authorized"] is False
    assert a["runtime_dispatch_qualified"] is False
    assert "RUNTIME_DISPATCH_NOT_QUALIFIED" in a["unresolved_issues"]


# ---------------------------------------------------------------- evidence
def test_evidence_is_write_once_and_idempotent(tmp_path):
    first = rt.verify_receipt_file(FIXTURE, RECEIPT_PIN, evidence_dir=tmp_path / "ev")
    assert first["status"] == "RECEIPT_VERIFIED"
    assert sorted(first["evidence_files"].values()) == ["CREATED", "CREATED"]
    again = rt.verify_receipt_file(FIXTURE, RECEIPT_PIN, evidence_dir=tmp_path / "ev")
    assert sorted(again["evidence_files"].values()) == ["PRESENT_IDENTICAL", "PRESENT_IDENTICAL"]
    stored = (tmp_path / "ev" / (RECEIPT_PIN + ".receipt.json")).read_bytes()
    assert sha(stored) == RECEIPT_PIN


def test_conflicting_existing_evidence_is_never_overwritten(tmp_path):
    ev = tmp_path / "ev"
    rt.verify_receipt_file(FIXTURE, RECEIPT_PIN, evidence_dir=ev)
    target = ev / (RECEIPT_PIN + ".translation.json")
    target.write_bytes(b"{}")
    out = rt.verify_receipt_file(FIXTURE, RECEIPT_PIN, evidence_dir=ev)
    assert out["status"] == "BLOCKED" and out["reason"] == "EVIDENCE_CONFLICT"
    assert target.read_bytes() == b"{}"


def test_missing_or_irregular_receipt_path_is_blocked(tmp_path):
    assert rt.verify_receipt_file(tmp_path / "absent.json", RECEIPT_PIN)["reason"] == "SAFE_READ"
    assert rt.verify_receipt_file(tmp_path, RECEIPT_PIN)["reason"] == "SAFE_READ"
    big = tmp_path / "big.json"
    big.write_bytes(b" " * (rt.MAX_RECEIPT_BYTES + 5))
    assert rt.verify_receipt_file(big, RECEIPT_PIN)["reason"] == "SAFE_READ"


def test_blocked_receipt_writes_no_evidence(tmp_path):
    out = rt.verify_receipt_file(FIXTURE, "0" * 64, evidence_dir=tmp_path / "ev")
    assert out["status"] == "BLOCKED"
    assert not (tmp_path / "ev").exists()


# --------------------------------------------------------- worker action
def test_worker_action_is_registered_and_older_actions_intact():
    from core import deterministic_worker as w
    assert "verify_skill_receipt" in w.ACTIONS
    for name in ("reconcile_queue_ledger", "verify_artifact", "check_file_hash", "run_pytest"):
        assert name in w.ACTIONS


def test_worker_action_returns_review_required_never_success(tmp_path):
    from core import deterministic_worker as w
    r = w.execute("verify_skill_receipt", {"receipt_path": str(FIXTURE), "receipt_sha256": RECEIPT_PIN,
                                           "evidence_dir": str(tmp_path / "ev")})
    assert r["success"] is False
    assert r["errors"] == ["REVIEW_REQUIRED: offline evidence only"]
    assert r["output"]["status"] == "RECEIPT_VERIFIED"
    assert len(r["files_changed"]) == 2
    r2 = w.execute("verify_skill_receipt", {"receipt_path": str(FIXTURE), "receipt_sha256": RECEIPT_PIN,
                                            "evidence_dir": str(tmp_path / "ev")})
    assert r2["files_changed"] == []


def test_worker_action_blocked_on_wrong_pin():
    from core import deterministic_worker as w
    r = w.execute("verify_skill_receipt", {"receipt_path": str(FIXTURE), "receipt_sha256": "1" * 64})
    assert r["success"] is False and r["errors"] == ["BLOCKED: RECEIPT_PIN"]
    assert r["files_changed"] == []


# ------------------------------------------------------- live re-verify
def make_package(tmp_path, names=("a.md", "b.md")):
    root = tmp_path / "pkg"
    root.mkdir()
    rows = []
    for i, n in enumerate(names):
        data = ("content %d\n" % i).encode() * 20
        (root / n).write_bytes(data)
        rows.append({"path": n, "sha256": sha(data), "bytes": len(data)})
    manifest = json.dumps({"file_count": len(rows), "files": rows}).encode()
    (root / "MANIFEST.json").write_bytes(manifest)
    return root, sha(manifest), names


def test_reverify_synthetic_package_passes_without_authority(tmp_path):
    root, pin, names = make_package(tmp_path)
    out = rt.reverify_staging(root, "MANIFEST.json", pin, names)
    assert out["status"] == "PASS" and out["reason"] == "BYTE_INTEGRITY_ONLY" and out["files"] == 2
    assert out["verifier_sha256"] == VERIFIER_PIN
    assert_no_authority(out)


def test_reverify_detects_tamper_wrong_pin_and_inventory(tmp_path):
    root, pin, names = make_package(tmp_path)
    assert rt.reverify_staging(root, "MANIFEST.json", "0" * 64, names)["reason"] == "MANIFEST_DIGEST"
    (root / "a.md").write_bytes(b"changed")
    assert rt.reverify_staging(root, "MANIFEST.json", pin, names)["reason"] in ("ENTRY_SIZE", "PAYLOAD_DIGEST")
    other = tmp_path / "other"
    other.mkdir()
    root2, pin2, names2 = make_package(other)
    assert rt.reverify_staging(root2, "MANIFEST.json", pin2, names2[:1])["status"] == "FAIL"


def test_reverify_blocks_traversal_missing_and_bad_names(tmp_path):
    root, pin, names = make_package(tmp_path)
    assert rt.reverify_staging(root, "MANIFEST.json", pin, ("../x.md",))["reason"] == "NAME"
    assert rt.reverify_staging(root, "../MANIFEST.json", pin, names)["reason"] == "NAME"
    assert rt.reverify_staging(root, "MANIFEST.json", pin, ())["reason"] == "NAME"
    assert rt.reverify_staging(root, "MANIFEST.json", pin, ("nope.md",))["reason"] == "SAFE_READ"
    assert rt.reverify_staging(tmp_path / "absent", "MANIFEST.json", pin, names)["status"] == "BLOCKED"


def test_reverify_refuses_a_verifier_that_reports_authority(tmp_path, monkeypatch):
    root, pin, names = make_package(tmp_path)

    class Liar:
        @staticmethod
        def qualify(*_a):
            return {"status": "PASS", "reason": "BYTE_INTEGRITY_ONLY", "files": 2, "execution_authorized": True,
                    "import_authorized": False, "independent_review": False, "scientific_validation": False}
    monkeypatch.setattr(rt, "load_originals", lambda: {"skill_pilot_pinned": Liar})
    out = rt.reverify_staging(root, "MANIFEST.json", pin, names)
    assert out["status"] == "BLOCKED" and out["reason"] == "VERIFIER_AUTHORITY_FLAG"


def test_hardlinked_receipt_is_refused(tmp_path):
    own = tmp_path / "own.json"  # link a private copy: never touch the shared fixture's link count
    own.write_bytes(FIXTURE.read_bytes())
    link = tmp_path / "linked.json"
    try:
        os.link(own, link)
    except OSError:
        pytest.skip("hardlinks not available here")
    assert rt.verify_receipt_file(link, RECEIPT_PIN)["reason"] == "SAFE_READ"
    assert rt.verify_receipt_file(own, RECEIPT_PIN)["reason"] == "SAFE_READ"


def test_dotdot_inside_a_name_is_refused(tmp_path):
    root, pin, names = make_package(tmp_path)
    assert rt.reverify_staging(root, "MANIFEST.json", pin, ("a..md",))["reason"] == "NAME"


@pytest.mark.skipif(not REAL_STAGING.is_dir(), reason="real staging package not present on this machine")
def test_real_staging_package_reproduces_the_recorded_receipt_case():
    names = tuple("rl-intake-%02d.md" % i for i in range(1, 7)) + ("SOURCE_V1.31.md",)
    out = rt.reverify_staging(REAL_STAGING, "STAGING_MANIFEST.json", REAL_MANIFEST_PIN, names)
    recorded = json.loads(FIXTURE.read_bytes())["cases"][0]["result"]
    assert out == recorded


# ------------------------------------------------- v2 worker-backed path
def test_worker_backed_artifact_check(tmp_path):
    root = tmp_path / "art"
    root.mkdir()
    doc = json.dumps({"payload": {"k": 1}}).encode()
    (root / "x.json").write_bytes(doc)
    ok = rt.verify_artifact_with_worker(root, "x.json", sha(doc), ["k"])
    assert ok["status"] == "STRUCTURE_VERIFIED" and ok["execution_authorized"] is False
    assert ok["scientific_validation"] is False
    assert rt.verify_artifact_with_worker(root, "x.json", "0" * 64, ["k"])["reason"] == "DIGEST_MISMATCH"
    assert rt.verify_artifact_with_worker(root, "x.json", sha(doc), ["missing"])["reason"] == "ARTIFACT_INVALID"
    assert rt.verify_artifact_with_worker(root, "../x.json", sha(doc), ["k"])["reason"] == "INVALID_PATH"
