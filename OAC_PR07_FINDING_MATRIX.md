# OAC PR07 finding matrix

Producer delivery only. A local passing test is not an independent qualification.

Baseline: PR06 `5467e0940e489ae5eb509fc6561531549e2bfd33`. PR #86 unmerged.

| Finding | PR06 IQ01 | PR07 producer status | Evidence |
|---|---|---|---|
| PR06-IQ-F2-01 | P0 OPEN | PRODUCER CLOSED, PENDING IQ | F2 is historical diagnostic. `execution_authorized` stays false. Current authority requires consume, live claim, STOP clear and a fresh principal. Loop VEGETA gate no longer treats F2 as INTEGRATE authority. |
| PR06-IQ-CLAIM-01 | P0 OPEN | PRODUCER CLOSED, PENDING IQ | Live TaskQueue claim, attempt, lease, tenant and digest are mandatory. Preparation-only cannot authorize review. Contract SHA, donor pins and candidate Git OID are recomputed. Per-attempt persistence. Scope is checked before donor I/O. |
| PR06-IQ-DELEGATION-01 | P0 OPEN | PRODUCER CLOSED, PENDING IQ | `admit_from_delegation` receives `loop.queue()`. VEGETA grants must be task-bound. Session reviewers need task/tenant/scope allowlist, not a name alone. HTTP F2 is limited to OAC-011. |
| PR06-IQ-EFFECT-01 | P0 OPEN | PRODUCER CLOSED, PENDING IQ | STOP, principal, live claim and snapshot are rechecked inside the lock. Consume journal is append-only. Corrupt or conflicting journal lines close the gate. Read-only completion is idempotent and recoverable. |

## Nine VEGETA regression groups

| Group | Producer result | Note |
|---|---|---|
| R01 | PASS isolated | Loopback HTTP submit/consume/F2 with fixture delegation. Not real VEGETA authentication. |
| R02 | PASS isolated | Unbound grant, owner, session allowlist, CSRF cookie refusal, task-bound grant. |
| R03 | PASS isolated | Invalid target refused before donor read. Preparation cannot replace a live claim. Contract change refused. Git OID distinct from donor digest. |
| R04 | PASS isolated | Released claim closes submit. |
| R05 | PASS isolated | Recorded → consumed → STOP blocks completion → COMPLETED_READ_ONLY. F2 never authorizes. |
| R06 | PASS isolated | Concurrent consume writes one consume event. |
| R07 | PASS isolated process restart | New process F2 readback. Corrupt journal CLOSED. Native AppContainer proofs not run: RAM below 8 GiB. |
| R08 | PASS isolated | T14 coordinator probe preserved. Git HEAD unchanged. Zero Knowledge/premium. 11 independent PASS results preserved as producer regressions. |
| R09 | PASS isolated | Other mission_id refused. DAG/oracle/commit remain unqualified. |

## Preserved independent results

11 scoped PASS from PR05/PR06 IQ remain producer-preserved: T02 T04 T07 T08 T09 T10 T11 T12 T16 T20 T23. T14 training coordinator probe rerun: two children VERIFIED_TRAINING, Git HEAD unchanged.

OAC-011 remains `PREPARED_NOT_ADMITTED`. Real VEGETA authentication was not executed.
