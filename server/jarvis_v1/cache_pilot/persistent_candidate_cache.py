"""Bounded disposable candidate cache. Trusted isolated root and pins required.
Not a source of authority. Only synthetic/non-sensitive fixtures permitted in this pilot.
"""
import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path
from orchestrator_v1.core.identity_lock import IdentityLock

def canonical(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")

def digest(x):
    return hashlib.sha256(canonical(x)).hexdigest()

class PersistentCandidateCache:
    def __init__(self,root,*,scope,model_digest,verifier_digest,context_digest,ttl=3600,max_entries=64,clock=time.time):
        if not isinstance(scope,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}",scope):
            raise ValueError("scope")
        for pin in (model_digest,verifier_digest,context_digest):
            if not isinstance(pin,str) or not re.fullmatch(r"[0-9a-f]{64}",pin):
                raise ValueError("pin")
        if type(ttl) is not int or not 1<=ttl<=86400 or type(max_entries) is not int or not 1<=max_entries<=256:
            raise ValueError("limits")
        self.root=Path(root)
        self.root.mkdir(parents=True,exist_ok=True)
        self.binding=[scope,model_digest,verifier_digest,context_digest,"ministral-3:3b",2048,256,0,True,"cache-v1"]
        self.ttl=ttl
        self.max_entries=max_entries
        self.clock=clock
    def _key(self,prompt):
        return digest([self.binding,prompt])
    def get(self,prompt):
        key=self._key(prompt)
        try:
            with IdentityLock(self.root/"cache.lock",timeout=1,label="candidate-cache"):
                p=self.root/(key+".json")
                if p.stat().st_size>100000 or p.is_symlink():return None
                record=json.loads(p.read_bytes())
                raw=record["raw"]
                stamp=record["created"]
                if record["key"]!=key or record["seal"]!=digest([key,stamp,raw]):return None
                if not 0<=self.clock()-stamp<=self.ttl:return None
                if not isinstance(raw,str) or len(raw)>16000:return None
                return raw
        except (OSError,ValueError,TypeError,KeyError,TimeoutError):
            return None
    def put(self,prompt,raw):
        if not isinstance(raw,str) or len(raw)>16000:return False
        key=self._key(prompt)
        stamp=self.clock()
        data=canonical(dict(key=key,created=stamp,raw=raw,seal=digest([key,stamp,raw])))
        if len(data)>100000:return False
        tmp=self.root/(uuid.uuid4().hex+".tmp")
        try:
            with IdentityLock(self.root/"cache.lock",timeout=1,label="candidate-cache"):
                # All cooperating writers create temporary files under this same lock.
                # A previous dead writer may have left an unpublished temporary.
                for orphan in self.root.glob("*.tmp"):
                    if re.fullmatch(r"[0-9a-f]{32}\.tmp",orphan.name) and not orphan.is_symlink() and orphan.is_file():
                        orphan.unlink()
                entries=sorted((p for p in self.root.glob("*.json") if re.fullmatch(r"[0-9a-f]{64}\.json",p.name)),key=lambda p:p.stat().st_mtime)
                target=self.root/(key+".json")
                others = [p for p in entries if p != target]
                while len(others) >= self.max_entries:
                    others.pop(0).unlink()
                with tmp.open("xb") as f:
                    f.write(data);f.flush();os.fsync(f.fileno())
                os.replace(tmp,target)
                return True
        except (OSError,ValueError,TimeoutError):
            return False
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
