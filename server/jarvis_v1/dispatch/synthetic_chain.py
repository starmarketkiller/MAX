"""One synthetic pass over the existing queue, dispatcher, and protocol.

The production TaskQueue file and the production dispatcher process are not
used. The dispatcher class runs against the caller's temporary queue.
"""
from __future__ import annotations

from jarvis_v1.dispatch.agent_protocol import AgentProtocol, artifact_digest, build_message
from jarvis_v1.dispatch.desktop_adapter import FIXED_CAPABILITY
from orchestrator_v1.core.dispatcher import DurableQueueDispatcher


class SyntheticOrchestrator:
    def __init__(self, adapter, *, review_state: str | None = None):
        self.queue = adapter.queue
        self.ledger = adapter.ledger
        self.adapter = adapter
        self.review_state = review_state
        self.worker_id = "synthetic-worker-a"
        self.last = None

    def process_task(self, task_id, claim_token=None):
        record = self.queue.get(task_id)
        capabilities = record["manifest"]["required_capabilities"]
        if capabilities != [FIXED_CAPABILITY]:
            raise AssertionError("capabilities changed")
        self.queue.assert_claim(task_id, claim_token)
        self.queue.transition(task_id, "RUNNING", executor=self.worker_id)
        artifact = {"summary": "rapporto sintetico", "worker_id": self.worker_id, "task_id": task_id}
        digest = artifact_digest(artifact)
        review = None
        if self.review_state:
            protocol = AgentProtocol(self.adapter, {"reviewer-1": "reviewer-1"})
            message = build_message(
                task_id=task_id, execution_id=claim_token, sender_id="reviewer-1",
                recipient="ledger", permissions=[FIXED_CAPABILITY], baseline="synthetic",
                artifact=artifact, state=self.review_state, correlation_id=f"{task_id}-review")
            review = protocol.deliver(message, connected=True, artifact=artifact)
            duplicate = protocol.deliver(message, connected=True, artifact=artifact)
            review = {**review, "duplicate": duplicate["reason"]}
        self.last = {"worker_id": self.worker_id, "claim_token": claim_token,
                     "artifact": artifact, "digest": digest, "review": review}
        return self.last


def run_dispatcher_once(adapter, *, review_state: str | None):
    orchestrator = SyntheticOrchestrator(adapter, review_state=review_state)
    dispatcher = DurableQueueDispatcher(orchestrator, poll_seconds=0.05, lease_seconds=30)
    worked = dispatcher.run_once()
    return {"worked": worked, "owner_id": dispatcher.owner_id, "result": orchestrator.last,
            "state": None if orchestrator.last is None else adapter.queue.get(
                orchestrator.last["artifact"]["task_id"])["state"]}


def recover_with_dispatcher(adapter):
    """Start the real dispatcher class on this temporary queue and stop it.

    The yield predicate refuses new claims. Startup still classifies a
    leftover RUNNING task as blocked.
    """
    orchestrator = SyntheticOrchestrator(adapter)
    dispatcher = DurableQueueDispatcher(
        orchestrator, poll_seconds=0.05, lease_seconds=30, yield_predicate=lambda: True)
    started = dispatcher.start()
    stopped = dispatcher.stop()
    return {"started": started, "stopped": stopped, "owner_id": dispatcher.owner_id}
