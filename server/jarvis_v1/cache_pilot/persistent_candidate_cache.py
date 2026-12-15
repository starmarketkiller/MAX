"""Bounded disposable candidate cache. Trusted isolated root and pins required.
Not a source of authority. Only synthetic/non-sensitive fixtures permitted in this pilot.
"""
import hashlib
import hmac
import json
import os
import re
import stat
import time
import uuid
from pathlib import Path
from orchestrator_v1.core.identity_lock import IdentityLock

def canonical(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")

def digest(x):
    return hashlib.sha256(canonical(x)).hexdigest()

class PersistentCandidateCache:
    def __init__(self,root,*,scope,model_digest,verifier_digest,context_digest,ttl=3600,max_entries=64,clock=time.time,seal_key=None,extra_binding=None):
        if not isinstance(scope,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}",scope):
            raise ValueError("scope")
        for pin in (model_digest,verifier_digest,context_digest):
            if not isinstance(pin,str) or not re.fullmatch(r"[0-9a-f]{64}",pin):
                raise ValueError("pin")
        if type(ttl) is not int or not 1<=ttl<=86400 or type(max_entries) is not int or not 1<=max_entries<=256:
            raise ValueError("limits")
        self.root=Path(root)
        self.root.mkdir(parents=True,exist_ok=True)
        if seal_key is not None and (type(seal_key) is not bytes or len(seal_key)<32):
            raise ValueError("seal key")
        extra=list(extra_binding or [])
        if len(extra)>4 or any(not isinstance(x,str) or not re.fullmatch(r"[a-zA-Z0-9_.:@-]{1,80}",x) for x in extra):
            raise ValueError("binding")
        self._seal_key=seal_key
        # F-S1: True only when entries carry a keyed seal; an unkeyed seal detects accidents, not forgery.
        self.storage_authenticated=seal_key is not None
        # F-G1: source/destination (or any caller-supplied identity) are part of the binding, so of every key.
        self.binding=[scope,model_digest,verifier_digest,context_digest,"ministral-3:3b",2048,256,0,True,"cache-v1"]+([extra] if extra else [])
        self.ttl=ttl
        self.max_entries=max_entries
        self.clock=clock
    def _key(self,prompt):
        return digest([self.binding,prompt])
    def _seal(self,key,stamp,raw):
        if self._seal_key is None:
            return digest([key,stamp,raw])
        return hmac.new(self._seal_key,canonical([self.binding,key,stamp,raw]),hashlib.sha256).hexdigest()
    def _read_bounded(self,p):
        """F-S2: one handle. The path is checked with lstat BEFORE opening and the OPEN handle is compared to it, so a swap between check
        and read (symlink, junction, other file) is refused; the read itself is bounded."""
        before=os.lstat(p)
        if not stat.S_ISREG(before.st_mode) or getattr(before,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400):
            raise OSError("not a plain file")
        with open(p,"rb") as handle:
            opened=os.fstat(handle.fileno())
            if not stat.S_ISREG(opened.st_mode) or (opened.st_ino,opened.st_dev)!=(before.st_ino,before.st_dev) or opened.st_size>100000:
                raise OSError("file changed identity")
            data=handle.read(100001)
        if len(data)>100000:
            raise OSError("too large")
        return data
    def get(self,prompt):
        key=self._key(prompt)
        try:
            with IdentityLock(self.root/"cache.lock",timeout=1,label="candidate-cache"):
                p=self.root/(key+".json")
                record=json.loads(self._read_bounded(p))
                raw=record["raw"]
                stamp=record["created"]
                if record["key"]!=key or not isinstance(record["seal"],str) or not hmac.compare_digest(record["seal"],self._seal(key,stamp,raw)):return None
                if not 0<=self.clock()-stamp<=self.ttl:return None
                if not isinstance(raw,str) or len(raw)>16000:return None
                return raw
        except (OSError,ValueError,TypeError,KeyError,TimeoutError):
            return None
    def discard(self,prompt):
        """F-R1 compensation: remove the entry for this prompt (used when the grant is lost right after publication)."""
        try:
            with IdentityLock(self.root/"cache.lock",timeout=1,label="candidate-cache"):
                (self.root/(self._key(prompt)+".json")).unlink(missing_ok=True)
                return True
        except (OSError,TimeoutError):
            return False
    def put(self,prompt,raw):
        if not isinstance(raw,str) or len(raw)>16000:return False
        key=self._key(prompt)
        stamp=self.clock()
        data=canonical(dict(key=key,created=stamp,raw=raw,seal=self._seal(key,stamp,raw)))
        if len(data)>100000:return False
        tmp=self.root/(uuid.uuid4().hex+".tmp")
        try:
            with IdentityLock(self.root/"cache.lock",timeout=1,label="candidate-cache"):
                # All cooperating writers create temporary files under this same lock.
                # A previous dead writer may have left an unpublished temporary.
                for orphan in self.root.glob("*.tmp"):
                    if re.fullmatch(r"[0-9a-f]{32}\.tmp",orphan.name) and not orphan.is_symlink() and orphan.is_file():
                        orphan.unlink()
                target=self.root/(key+".json")
                with tmp.open("xb") as f:
                    f.write(data);f.flush();os.fsync(f.fileno())
                os.replace(tmp,target)             # F-S3: publish FIRST ...
                try:                               # ... then evict; a failure here never turns a published entry into a failed put
                    entries=sorted((p for p in self.root.glob("*.json") if re.fullmatch(r"[0-9a-f]{64}\.json",p.name)),key=lambda p:p.stat().st_mtime)
                    others=[p for p in entries if p != target]
                    while len(others) >= self.max_entries:
                        others.pop(0).unlink()
                except OSError:
                    pass
                return True
        except (OSError,ValueError,TimeoutError):
            return False
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
