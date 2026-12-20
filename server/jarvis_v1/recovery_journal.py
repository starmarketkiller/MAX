"""Isolated journal transaction; callers must supply trusted resource attestations."""
import json, os, re, tempfile
from pathlib import Path
from orchestrator_v1.core.identity_lock import IdentityLock
from jarvis_v1.recovery_verification import complete_recovery
from contextlib import nullcontext

def recover_record(root, execution_id, *, attest_owner, inspect, cleanup):
    if not isinstance(execution_id,str) or not re.fullmatch(r"[0-9a-f]{32}",execution_id):
        raise ValueError("execution identity")
    root=Path(root)
    path=root/(execution_id+".json")
    with IdentityLock(root/(execution_id+".lock"),timeout=2,label="recovery-journal"):
        record=json.loads(path.read_text(encoding="utf-8"))
        if record.get("execution_id") != execution_id:
            raise ValueError("journal identity mismatch")
        if record.get("state") not in {"ACTIVE","CLEANING","RECOVERY_BLOCKED"}:
            return {"state":"RECOVERY_BLOCKED","reason":"STATE_UNVERIFIED"}
        outcome=complete_recovery(record,lock=nullcontext(),attest_owner=attest_owner,inspect=inspect,cleanup=cleanup)
        updated={**record,**outcome}
        fd,tmp=tempfile.mkstemp(dir=root,prefix=execution_id+".",suffix=".tmp")
        try:
            with os.fdopen(fd,"w",encoding="utf-8") as f:
                json.dump(updated,f,sort_keys=True)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
        return outcome
