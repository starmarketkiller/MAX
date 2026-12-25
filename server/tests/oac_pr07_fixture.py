"""Isolated live-claim fixture for OAC-011 review tests. Not real VEGETA authentication."""
import time
from pathlib import Path


def queue_live_claim(loop, pa, *, lease_seconds=300):
    from jarvis_v1.minimum import review_bridge
    review_bridge.admit_owner_readonly(owner_session(pa, "fixture-owner-admission"))
    q = loop.queue()
    loop.submit_readonly_oac011()
    task = q.claim_next("fixture-dispatch", lease_seconds=lease_seconds)
    q.transition(task["task_id"], "RUNNING", _claim_token=task["dispatch_claim"]["token"])
    task = q.get(task["task_id"])
    return task["task_id"], task["dispatch_claim"]["token"], int(task.get("dispatch_attempts") or 0)


def owner_session(pa, jti="pr07-owner"):
    return pa.admit_from_session(
        "synthetic", lambda _: {"sub": pa.configured_owner_user(), "jti": jti, "exp": time.time() + 300},
        kinds=["independent_review"])


def task_bound_vegeta(sd, store, owner, loop, task_id, token, ttl=120):
    issued = sd.issue(store, owner, service_id="vegeta", kinds=["independent_review"], ttl_s=ttl,
                      queue=loop.queue(), task_id=task_id, claim_token=token)
    principal = sd.admit_from_delegation(store, issued.secret, queue=loop.queue(), kinds=["independent_review"])
    return issued, principal


def write_allowlist(common, subject_id, task_id, tenant_id):
    common.atomic_write_json(common.state_dir() / "review_allowlist.json", {
        "sessions": [{"subject_id": subject_id, "task_id": task_id, "tenant_id": tenant_id, "scope": "independent_review"}]
    })
