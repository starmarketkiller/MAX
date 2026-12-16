# Authorized mission lifecycle 01

Baseline `6641bb3891c46312f2ebb5634bfe9ee33dde55a7` on `cursor/claim-evolution-convergence-a146`. The two claims stay distinct. No production dispatcher, no push, no deploy.

Manifest SHA-256: `0628f3dcd1e84143b1a99843244bc76dc8dfaa86f0ae2867786cd5c6ae6f00dd` (`contracts/authorized_mission_lifecycle_v1.json`).

## What is chained after a grant

The grant is an argument. Nothing in this candidate sets `approved`.

| Owner step | After a valid grant |
| --- | --- |
| Approval | Manual. Still required |
| Planner consultation | Chained. `consult_plan` returns `PLANNED_NOT_AUTHORIZED` and does not authorize |
| Enqueue | Chained. `submit_idempotent` |
| One dispatcher claim | Chained. `claim_next` once, holder `authorized-lifecycle` |
| Production dispatcher start | Not done |

Eliminated as separate owner actions: consult, enqueue, and the single claim. Remaining: the approval. Residual: starting `DurableQueueDispatcher`.

A team is issued from that claim. One `TEAM_MESSAGE` carries evidence. `REVIEW_COMPLETED` is a different event and does not approve. `process_task` is not called. `execution_truth` is `NOT_EXECUTED` and `result_packet` stays empty.

## Continuity while WAITING_PROVIDER

`waiting_provider_context` keeps the mission id, the task id, the roles, the evidence id, the review id and the claim fingerprint. It does not keep the token or a delegation secret. `issue_team_from_pickup` raises `BRIDGE_PICKUP_CANNOT_ISSUE_TEAM`.

## Evolution 08

TC05 `de28ece247d1f31614ea70b5299527b52010a959` adds `project_mission_drafts` on `evolution_intake.py`. That commit is not this baseline. The function was not copied. Drafts from the intake that is on this baseline are refused with `DRAFT_NOT_AUTHORIZED`.

## VEGETA

Atomic result commit: section C of the desktop-accelerator review, recorded in `startup_reconcile`, says an ordinary append is not the same exclusive writer as `append_once`. This lifecycle calls `observe` and does not apply a repair. It writes no result packet. A claimed row is not a committed result.

Execution truth: the master record says a request-level success is not execution truth, and `close_request` is not execution truth. A pickup is recorded as `NOT_EXECUTED`. The VEGETA packet from `vegeta_transport` stays `manual-handoff` and is not sent.

## Tests

`test_authorized_mission_lifecycle.py` and `test_claim_evolution_contract.py`: 11 passed after the manifest check. Regression `test_team_collaboration_conv02.py`, `test_jv_orch_05a_mission_planner.py`, `test_runtime_correction_02.py`: 37 passed. No model call.
