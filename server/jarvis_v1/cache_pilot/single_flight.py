"""Synthetic-only cooperating producer lock. No production authorization.
The lock spans lookup, compute, validation and publication.
"""
from orchestrator_v1.core.identity_lock import IdentityLock
from jarvis_v1.cache_pilot.persistent_candidate_cache import digest
from contextlib import contextmanager
import re

class SingleFlight:
    def __init__(self,cache,*,grant_scope,timeout=5):
        if not isinstance(grant_scope,str) or not re.fullmatch(r"[0-9a-f]{64}",grant_scope):
            raise ValueError("grant scope")
        if type(timeout) not in (int,float) or not 0<timeout<=60:
            raise ValueError("timeout")
        if cache.binding[3]!=grant_scope:raise ValueError("cache context must match grant scope")
        self.cache=cache
        self.scope=grant_scope
        self.timeout=timeout
    @contextmanager
    def hold(self,prompt):
        key=digest([self.cache.binding,self.scope,prompt])
        with IdentityLock(self.cache.root/("flight-"+key+".lock"),timeout=self.timeout,label="candidate-flight"):
            yield
    def execute(self,prompt,*,admit,validate,produce,guard=None):
        with self.hold(prompt):
            if admit() is not True:return ("BLOCKED",None)
            raw=self.cache.get(prompt)
            reused=raw is not None
            if not reused:
                if admit() is not True:return ("BLOCKED",None)
                raw=produce()
            if not isinstance(raw,str) or validate(raw) is not True:
                return ("REVIEW_REQUIRED",None)
            # F-R1: fresh admission + publication under the caller's guard (the lock a revocation also takes); a grant lost right
            # after publication takes the entry back, so nothing stays published for a revoked grant.
            with (guard() if guard is not None else __import__("contextlib").nullcontext()):
                if admit() is not True:return ("BLOCKED",None)
                if not reused and not self.cache.put(prompt,raw):
                    return ("DEFERRED",None)
                if admit() is not True:
                    if not reused and hasattr(self.cache,"discard"):self.cache.discard(prompt)
                    return ("BLOCKED",None)
            return ("REUSED" if reused else "PRODUCED",raw)
