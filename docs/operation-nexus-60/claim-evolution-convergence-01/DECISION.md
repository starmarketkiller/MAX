# Claim and Evolution convergence 01

Baseline TC04 `753606c7ed33db2fb6f68fd57fc15ebcd6d87c3d`. Evolution candidate `87b455efc43f91bc9c4ee698d11733420c2dc7c1`. Decision: keep the two claims distinct under one contract. Do not merge their stores or their tokens.

`evolution_intake.py` and its test are unchanged. The dispatcher, the bridge, the queue, identity and the planner are unchanged.

## Why they stay separate

The durable claim is `TaskQueue.claim_next`. The holder is the dispatcher. The secret is `dispatch_claim.token`. Identity V2 (`admit_from_claim`) and service delegation accept that token only while the task is `QUEUED` or `RUNNING`. The delegation expires with the claim and dies if `dispatch_attempts` changes. Recovery of an orphaned `RUNNING` task clears the claim and blocks. It does not replay the effect.

The bridge pickup is `LocalAgentBridge.claim`. It runs after the dispatcher has released its claim and the task is `WAITING_PROVIDER`. The proof is `owner_admit` (that state plus the owner scope), not the dispatch token. The pickup has its own token, a public `claim_id` that is not the token, an identity, a task digest and its own attempt. Renew and result ask admission again. Revocation drops the token. An expired lease returns the job to the bridge queue. A model wait gives the attempt back.

One token cannot cover both lifetimes. `WAITING_PROVIDER` is not an active identity state, so a pickup token cannot issue a `MissionTeam`. Putting the pickup secret into `dispatch_claim` would let the bridge impersonate the dispatcher.

The shared contract is the shape, not the store: holder, a secret that stays out of events, expiry, attempt, task binding, revocation, and a second admission check before an effect.

## Compatibility

| Piece | Durable dispatch | Bridge pickup |
| --- | --- | --- |
| Dispatcher | Takes and releases this claim | Starts only after the task is `WAITING_PROVIDER` |
| ACE knowledge-reuse gates | Advisory. Not authority for either claim | Same |
| Service delegation | Bound to this token and this attempt | Not bound. A pickup token is refused by identity V2 |
| Identity V2 | `PROOF_TASK_CLAIM` | No |
| STOP | `build_dispatch_admit` after the claim | Checked on claim, renew and result |
| Revocation | A replaced or released token fails `assert_claim` | `revoke_pickup` |
| Resource Governor | `model_admission` is not part of the claim. A busy model is a wait inside `call_local_model` | A wait returns the bridge attempt |
| Recovery | Orphaned `RUNNING` becomes `BLOCKED` | `reconcile_claim_events` is idempotent |

## Recovered workflows

These already exist and stay the path. No new planner, team or exchange.

- `jarvis_v1.mission_planner.consult_plan` writes a plan manifest and does not enqueue or authorize.
- `MissionTeam` issues one service delegation per role, bound to the durable claim.
- `TeamExchange` records `TEAM_MESSAGE`. A message is not an approval and not a review.
- `evolution_intake.project_gaps` projects blocked company work into drafts. `executable` is false and `verification` is `NOT_VERIFIED`.

## Factory and teams

An approved draft may later be read by the existing planner. A team may be issued only while the durable claim is held. The bridge pickup never issues a team and never starts a mission. Independent review stays outside both claims and outside the exchange.

## Owner steps that are still manual

1. Approve the draft.
2. Consult the existing planner.
3. Enqueue a task.
4. Start the dispatcher.

The missing links are those four steps, plus the fact that a team cannot cross into the bridge pickup. Closing them inside the dispatcher or the bridge is Claude's shared surface. This candidate only names them and refuses to perform them.

One further gap stays on the dispatcher: its `TASK_CLAIMED` is not `append_once`, while the bridge claim events are. That is a dispatcher change, not a reason to add a third claim store.
