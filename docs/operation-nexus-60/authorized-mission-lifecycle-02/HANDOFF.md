# Authorized mission lifecycle 02

Ancestor `9fd0c100f6e748ac2071d1998cc9406a968bbce7` on `cursor/claim-evolution-convergence-a146`. The lifecycle 01 manifest stays recorded as SHA-256 `0628f3dcd1e84143b1a99843244bc76dc8dfaa86f0ae2867786cd5c6ae6f00dd`. This delivery replaces the file contents and locks the new hash below. The two claims stay distinct. `DurableQueueDispatcher.start` is not called. No push, no deploy.

Manifest SHA-256: `20acfb42b0a7fbf04d2796c00fa3c27d19a240ab9150661c77c2ab5edaa289aa` (`contracts/authorized_mission_lifecycle_v1.json`).

TC05 tip read, not checked out: `babb17aa13228d85f63143bb968474bb7e3d6505` on `integration/total-convergence-05`. Evolution 08 `de28ece247d1f31614ea70b5299527b52010a959` is on this branch as cherry-pick `71c4a981`. `evolution_intake.py` was not rewritten.

## Contract

`BRIDGE_PICKUP` now says an expired lease returns to `QUEUED` only while `LEASED`. `FINALIZING` is closed by Claude's `reconcile_finalizing` and is not reimplemented here. `revoke_pickup` returns `False` during `FINALIZING`. `identity_v2` stays `False`. `proof_task_claim` is `False`. `bridge_scheme` is `NEXUS-BRIDGE-2`.

## Shared residuals

`DurableQueueDispatcher._dispatch_once` writes `TASK_CLAIMED` with `append_once` and dedupe key `TASK_CLAIMED:{task_id}:{attempt}`. A second write of that key does not add an event. `admit` returning false blocks before `process_task`, so the claim event is not execution.

`accept_local_bridge_result` transitions the queue and then writes `TASK_COMPLETED` or `APPROVAL_REQUIRED` with `append_once`. A crash between those two stores is still possible. `observe()` does not repair it. No new transaction manager was added.

`NonBlockingPolicy.block` accepts an optional `until`. When the clock is at or past `until`, `evaluate` does not resume the task. The default `until` is absent, so an existing wait still resumes when its need is met.

`local_agent_bridge.py`, `app.py`, `bridge_identity.py`, and `service.py` were not edited.

## Execution

The default `run_authorized` still does not call `process_task`. `execution_truth` stays `NOT_EXECUTED` and the result packet stays empty.

`execution={"run": True}` is the isolated path. It enqueues `check_file_hash` against one fixture file and calls the existing `process_task` once while the durable claim is held. The ledger shows `TASK_STARTED` and `TOOL_USED`. A second call finds `COMPLETED` and does not call `process_task` again. `STOP` checked immediately before that call does not enter `process_task`.

`model_admission` is called with `residents=[]` and `free_gb=8.0`, so `/api/ps` is not used. A model denial does not block the hash check.

The packet stored by the existing worker is not an atomic cross-store commit. `atomic_result_commit` is `WITHHELD`.

## Collaboration and review

Two roles, `researcher` and `analyst`, exchange one `TEAM_MESSAGE`. That message is not approval and not review. `waiting_provider_context` still carries no token and no secret. `issue_team_from_pickup` still raises `BRIDGE_PICKUP_CANNOT_ISSUE_TEAM`.

After an observed execution, a second `REVIEW_COMPLETED` (`review-packet:{task_id}`) says `AWAITING_INDEPENDENT_REVIEW` with `approves` false. `vegeta_transport` returns `sent` false and `invocation` `manual-handoff`. Nothing is sent.

`project_mission_drafts` returns `executable` false and `authorization_level` `NONE_DRAFT`. `accept_grant` refuses that mission.

## Measurement

| Surface | Result |
| --- | --- |
| Approval | Manual |
| Planner, enqueue, one claim | Chained |
| Production dispatcher | Not started |
| Fixture | One isolated file hash |
| Local execution | One `process_task` on the opt-in path |
| Production execution | None |
| Duplicate claim while the lease is live | None. Two processes, one winner |
| Recovery after a killed claimer | The live lease blocks a second claim. After the lease time is past, one new claim is taken and `TASK_STARTED` is still absent |
| Evidence | `TEAM_MESSAGE`, `REVIEW_COMPLETED`, and on the opt-in path `TASK_STARTED` plus `TOOL_USED` |
| Resource | Governor consulted with an explicit resident list. No model load |
| Open | `ATOMIC_RESULT_COMMIT`, `CROSS_STORE_ATOMICITY`, `FINALIZING_FENCE_OWNED_BY_TC05`, `START_PRODUCTION_DISPATCHER` |

## Tests

`test_authorized_mission_lifecycle.py`, `test_authorized_mission_lifecycle_02.py`, `test_claim_evolution_contract.py`, `test_non_blocking_policy_gate_03.py`, `test_evolution_08.py`: 70 passed. `test_durable_queue_dispatcher_v1.py`, `test_local_agent_bridge_v1.py`, `test_team_collaboration_conv02.py`, `test_jv_orch_05a_mission_planner.py`, `test_runtime_correction_02.py`: 65 passed. No model call. The full server suite was not run.

## For Claude

On `integration/total-convergence-05`, update `test_known_open_the_dispatcher_claim_event_is_not_idempotent_yet` so it records that `TASK_CLAIMED` now uses `append_once`. Keep the finding history. Do not delete the test.

The compatibility assertion that requires the substring `expired lease returns the job to QUEUED` needs the narrower sentence: an expired `LEASED` pickup returns to `QUEUED`, and `FINALIZING` does not.

The convergent join is this contract text plus the FINALIZING fence already on TC05. This branch does not contain that fence.

## For VEGETA

Atomic result commit remains open. An ordinary result packet is not that commit. Execution truth is `OBSERVED` only on the opt-in hash path. The default path is still `NOT_EXECUTED`. The VEGETA packet is prepared and not sent.
