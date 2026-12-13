"""Bounded read-only skill adapter; reuse canonical worker, never dispatch arbitrary actions.
Trusted caller supplies an isolated immutable artifact root and expected digest.
"""
from pathlib import Path
import re
def verify_skill_artifact(worker,root,relative,expected_sha256,required_keys):
    def fail(reason):
        return dict(status="BLOCKED",reason=reason,execution_authorized=False)
    try:
        if not isinstance(relative,str) or not re.fullmatch(r"[A-Za-z0-9_./-]{1,200}",relative):
            return fail("INVALID_PATH")
        parts=relative.split("/")
        if any(x in ("",".","..") for x in parts) or not relative.endswith(".json"):
            return fail("INVALID_PATH")
        if not isinstance(expected_sha256,str) or not re.fullmatch(r"[a-f0-9]{64}",expected_sha256):
            return fail("INVALID_DIGEST")
        if not isinstance(required_keys,(list,tuple)) or not required_keys or any(not isinstance(k,str) or not k for k in required_keys):
            return fail("INVALID_KEYS")
        root=Path(root).resolve(strict=True)
        p=root
        for part in parts:
            p=p/part
            if p.is_symlink() or not p.resolve().is_relative_to(root):return fail("OUTSIDE_ROOT")
        if not p.is_file() or p.stat().st_size>1000000:return fail("INVALID_ARTIFACT")
        before=worker.check_file_hash(str(p),expected_sha256)
        if before.get("success") is not True:return fail("DIGEST_MISMATCH")
        result=worker.verify_artifact(str(p),list(required_keys))
        after=worker.check_file_hash(str(p),expected_sha256)
        if after.get("success") is not True:return fail("DIGEST_MISMATCH")
        if result.get("success") is not True:return fail("ARTIFACT_INVALID")
        return dict(status="STRUCTURE_VERIFIED",sha256=expected_sha256,artifact=relative,
                    required_keys=list(required_keys),scientific_validation=False,execution_authorized=False)
    except Exception:
        return fail("VERIFICATION_ERROR")
