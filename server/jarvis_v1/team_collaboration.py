"""NEXUS team collaboration (Convergence 02 / Mission D): the Guided Collaboration pilot 08 (MissionTeam + TeamExchange), ported onto the ORIGINAL claim,
service-delegation, queue and ledger contracts, with three hardening changes over the pilot:
  1. messages are TEAM_MESSAGE events, not TOOL_USED (a message is not a tool execution; projections that count tools stay correct);
  2. idempotency by message id goes through EventLedger.append_once (stable key), not read-then-append under a process-local lock;
  3. the message budget and the replay/conflict check are one atomic section across instances and processes (the ledger's own IdentityLock mechanism).
Honest scope: same-process secrets (MissionTeam holds every member's secret in memory, as in the pilot), no production transport, no model is called here,
and a message is evidence exchange, never an approval: nothing in this module authorises execution or an independent review.
Jarvis issues the team; members talk to each other directly through the exchange, each send/receive re-admitting the principal (claim, expiry, revocation)."""
import json
import re
from threading import RLock

from jarvis_v1 import service_delegation as sd
from orchestrator_v1.core.identity_lock import IdentityLock

EVENT_TYPE = "TEAM_MESSAGE"
MESSAGE_KIND = "GUIDED_MESSAGE_V1"
MESSAGE_ID_RE = re.compile(r"[a-zA-Z0-9_-]{1,64}")
MAX_BODY_BYTES = 8192
MAX_TEAM = 8


class MissionTeam:
    """Distinct claim-bound roles for one mission: one service delegation per role, kind `collaboration`, short TTL."""

    def __init__(self, store, queue, owner, task_id, claim_token, roles, ttl_s=120):
        self.store, self.queue, self.owner, self.task_id = store, queue, owner, task_id
        self.grants = {}
        if not roles or len(roles) > MAX_TEAM or len(set(roles)) != len(roles):
            raise ValueError("invalid team")
        try:
            for role in roles:
                self.grants[role] = sd.issue(store, owner, service_id=role, kinds=["collaboration"], ttl_s=ttl_s, queue=queue, task_id=task_id,
                                             claim_token=claim_token)
        except Exception:
            self.close()
            raise

    def admit(self, secret):
        principal = sd.admit_from_delegation(self.store, secret, queue=self.queue, kinds=["collaboration"])
        principal.check()
        if principal.task_id != self.task_id or principal.service_id not in self.grants or principal.delegation_id != self.grants[principal.service_id].delegation_id:
            raise PermissionError("not a team member")
        return principal

    def close(self):
        for grant in self.grants.values():
            sd.revoke(self.store, self.owner, grant.delegation_id)


class TeamExchange:
    def __init__(self, team, ledger, max_messages=12):
        if type(max_messages) is not int or not 1 <= max_messages <= 32:
            raise ValueError("budget")
        self.team, self.ledger, self.limit = team, ledger, max_messages
        self._lock = RLock()

    def _rows(self):
        return [e for e in self.ledger.read_for_task(self.team.task_id) if e["event_type"] == EVENT_TYPE and e["payload"].get("kind") == MESSAGE_KIND]

    @staticmethod
    def _same(existing, payload):
        return all(existing["payload"].get(k) == v for k, v in payload.items())

    def send(self, secret, recipient, message_id, body, reply_to=None):
        with self._lock:
            sender = self.team.admit(secret)
            if recipient not in self.team.grants or recipient == sender.service_id:
                raise PermissionError("recipient")
            self.team.admit(self.team.grants[recipient].secret)               # the destination must still be an active member
            if not isinstance(message_id, str) or not MESSAGE_ID_RE.fullmatch(message_id):
                raise ValueError("message id")
            if not isinstance(body, dict) or len(json.dumps(body, allow_nan=False).encode("utf-8")) > MAX_BODY_BYTES:
                raise ValueError("body")
            payload = {"kind": MESSAGE_KIND, "sender": sender.service_id, "recipient": recipient, "message_id": message_id, "body": body,
                       "reply_to": reply_to, "delegation_id": sender.delegation_id}
            with IdentityLock(self.ledger.path + ".team", timeout=10.0, label="team-exchange"):
                rows = self._rows()
                for event in rows:
                    if event["payload"]["message_id"] == message_id:
                        if not self._same(event, payload):
                            raise ValueError("message conflict")
                        return event
                if len(rows) >= self.limit:
                    raise ValueError("message budget")
                if reply_to is not None and not [e for e in rows if e["event_id"] == reply_to and e["payload"]["recipient"] == sender.service_id
                                                 and e["payload"]["sender"] == recipient]:
                    raise ValueError("invalid reply")
                self.team.admit(secret)                                       # revocation between the checks and the write
                self.team.admit(self.team.grants[recipient].secret)
                event, created = self.ledger.append_once(EVENT_TYPE, self.team.task_id, payload, actor=sender.subject,
                                                         dedupe_key="team-msg:%s:%s" % (self.team.task_id, message_id))
                if not created and not self._same(event, payload):
                    raise ValueError("message conflict")
                return event

    def receive(self, secret):
        with self._lock:
            principal = self.team.admit(secret)
            rows = [e for e in self._rows() if e["payload"]["recipient"] == principal.service_id]
            self.team.admit(secret)
            return rows
