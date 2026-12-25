"""Child process that dies after completion intent. Fixture identity is not real VEGETA or OWNER admission."""
import os
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(SERVER / "tests"))


def main():
    os.environ["NEXUS_MIN_CRASH_AFTER"] = "readonly_intent"
    from jarvis_v1.minimum import loop, review_bridge
    from jarvis_v1 import principal_admission as pa
    from jarvis_v1 import service_delegation as sd
    from oac_pr07_fixture import owner_session, task_bound_vegeta

    owner = owner_session(pa, "pr09-death-owner")
    review_bridge.admit_owner_readonly(owner)
    loop.submit_readonly_oac011()
    claimed = loop.run_mission()
    if claimed.get("outcome") != "AWAITING_AUTHENTICATED_REVIEW":
        return 2
    task = loop.queue().get("TASK_OAC_011")
    token = task["dispatch_claim"]["token"]
    attempt = int(task["dispatch_attempts"])
    snapshot = review_bridge.server_snapshot("OAC-011", attempt, require_live_claim=True)
    store = sd.DelegationStore(Path(os.environ["NEXUS_MIN_STATE"]) / "delegations.json")
    _, principal = task_bound_vegeta(sd, store, owner, loop, "TASK_OAC_011", token)
    if not review_bridge.submit_review(principal, dict(snapshot, verdict="APPROVE"))["accepted"]:
        return 3
    review_bridge.consume_review(principal, "OAC-011", attempt)
    os._exit(91)


if __name__ == "__main__":
    raise SystemExit(main())
