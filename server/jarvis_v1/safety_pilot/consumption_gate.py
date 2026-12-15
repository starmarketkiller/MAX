"""Cooperative pilot: serialize publication against canonical delegation revocation.
A durable reservation is burned before effect; crash recovery never auto-replays.
Trusted root and caller, no hostile filesystem or queue-release atomicity guarantee.
"""
import os
from jarvis_v1.safety_pilot.owner_fixture import OwnerFixtureGate
from orchestrator_v1.core.identity_lock import IdentityLock

class ConsumptionGate(OwnerFixtureGate):
    def publish(self,secret,payload):
        # Same lock used by original DelegationStore.mutate, not a second authority.
        with IdentityLock(self.store._lock_path,timeout=3,label="safety-consumption"):
            self.check(secret)
            import hashlib
            if type(payload) is not bytes or hashlib.sha256(payload).hexdigest()!=self.expected:
                raise PermissionError("content mismatch")
            marker=self.root/("consumed-"+self.delegation_id)
            try:
                with marker.open("xb") as f:
                    f.write(b"RESERVED_NO_REPLAY")
                    f.flush();os.fsync(f.fileno())
            except FileExistsError as exc:
                raise PermissionError("already consumed") from exc
            return super().publish(secret,payload)
