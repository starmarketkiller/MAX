"""DA01 Workforce integration: a dynamic mission team formed by the Jarvis operator under an owner delegation.

The original Workforce collaboration module (jarvis_v1/team_collaboration.TeamExchange) is reused UNCHANGED for direct
messages between members, recorded as TEAM_MESSAGE events in the original EventLedger. Its MissionTeam issues one
service delegation per role from an authenticated OWNER session; inside the autonomous loop that session is not present,
and creating one would be impersonation. DelegatedTeam supplies the same interface (grants, admit, close) with grants
derived from the signed owner delegation instead:
  * each role gets a random secret (only its hash is stored), bound to the delegation, the task id and the claim token;
  * admit() re-checks on EVERY send/receive: delegation signature, expiry, revocation, STOP, the task claim still held,
    and membership; a revoked delegation or a lost claim ends the team immediately;
  * members are local agent identities; no member can approve anything (approval stays the bound review + receipt).
"""
import hashlib
import secrets
from dataclasses import dataclass

from . import delegation as D

ROLES = {"implementer": "agent-a", "reviewer": "agent-b", "arbiter": "agent-c", "coordinator": "jarvis"}


@dataclass
class Grant:
    role: str
    secret: str
    delegation_id: str


@dataclass
class Principal:
    service_id: str
    delegation_id: str
    subject: str
    task_id: str


class DelegatedTeam:
    def __init__(self, delegation_id, queue, task_id, claim_token, roles=tuple(ROLES)):
        self.rec = D.load(delegation_id)                         # must be active right now
        if "team_exchange" not in self.rec["tools"]:
            raise D.DelegationError("TOOL_NOT_DELEGATED:team_exchange")
        if not roles or len(set(roles)) != len(roles) or not set(roles) <= set(ROLES):
            raise ValueError("invalid team")
        self.queue, self.task_id, self.claim_token, self.delegation_id = queue, task_id, claim_token, delegation_id
        self.grants = {r: Grant(r, secrets.token_urlsafe(24), delegation_id) for r in roles}
        self._hashes = {hashlib.sha256(g.secret.encode()).hexdigest(): r for r, g in self.grants.items()}
        self.closed = False
        D.activity(delegation_id, "TEAM_FORMED", {"task_id": task_id, "roles": {r: ROLES[r] for r in roles}})

    def admit(self, secret):
        if self.closed:
            raise PermissionError("team closed")
        D.load(self.delegation_id)                               # signature, expiry, revocation, STOP
        self.queue.assert_claim(self.task_id, self.claim_token)  # fencing: the mission is still ours
        role = self._hashes.get(hashlib.sha256((secret or "").encode()).hexdigest())
        if role is None:
            raise PermissionError("not a team member")
        return Principal(service_id=role, delegation_id=self.delegation_id, subject="%s@%s" % (ROLES[role], "jarvis-operator:" + self.delegation_id),
                         task_id=self.task_id)

    def close(self):
        if not self.closed:
            self.closed = True
            D.activity(self.delegation_id, "TEAM_CLOSED", {"task_id": self.task_id})
