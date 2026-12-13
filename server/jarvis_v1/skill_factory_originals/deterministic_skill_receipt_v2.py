"""Verify pinned bytes in a private temporary copy using existing worker."""
import hashlib,json,re
from pathlib import Path
from tempfile import TemporaryDirectory
from deterministic_skill_receipt import verify_skill_artifact
def verify_pinned_skill(worker,root,relative,digest,keys):
    def fail(reason):
        return dict(status="BLOCKED",reason=reason,execution_authorized=False)
    try:
        if not isinstance(relative,str) or not re.fullmatch(r"[A-Za-z0-9_./-]{1,200}",relative) or not relative.endswith(".json"):
            return fail("INVALID_PATH")
        parts=relative.split("/")
        if any(not x or x in {".",".."} or x.endswith(".") or x.split(".")[0].upper() in {"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))} for x in parts):
            return fail("INVALID_PATH")
        if not isinstance(digest,str) or not re.fullmatch(r"[a-f0-9]{64}",digest):
            return fail("INVALID_DIGEST")
        if not isinstance(keys,(tuple,list)) or not keys or any(not isinstance(k,str) or not k for k in keys):
            return fail("INVALID_KEYS")
        root=Path(root).resolve(strict=True)
        p=root
        for part in parts:
            p=p/part
            if p.is_symlink() or getattr(p.lstat(),"st_file_attributes",0)&1024 or not p.resolve().is_relative_to(root):
                return fail("OUTSIDE_ROOT")
        if not p.is_file():return fail("INVALID_ARTIFACT")
        with p.open("rb") as f:raw=f.read(1000001)
        if len(raw)>1000000:return fail("INVALID_ARTIFACT")
        if hashlib.sha256(raw).hexdigest()!=digest:return fail("DIGEST_MISMATCH")
        def unique(pairs):
            obj={}
            for k,v in pairs:
                if k in obj:raise ValueError("duplicate key")
                obj[k]=v
            return obj
        def reject_constant(value):raise ValueError("nonfinite")
        doc=json.loads(raw,object_pairs_hook=unique,parse_constant=reject_constant)
        if not isinstance(doc,dict) or not isinstance(doc.get("payload"),dict):
            return fail("ARTIFACT_INVALID")
        with TemporaryDirectory(prefix="nexus-skill-") as d:
            (Path(d)/"pinned.json").write_bytes(raw)
            result=verify_skill_artifact(worker,d,"pinned.json",digest,keys)
        if result["status"]=="STRUCTURE_VERIFIED":result["artifact"]=relative
        return result
    except Exception:return fail("VERIFICATION_ERROR")
