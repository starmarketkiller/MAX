# OAC PR06 producer matrix T01–T23

Producer delivery only. A local passing test is not an independent qualification.

Independent PR05 IQ01: 11 scoped PASS, 7 FAIL, 5 NOT TESTED.

| ID | Independent PR05 | PR06 producer status | Note |
|---|---|---|---|
| T01 | FAIL | RESIDUAL OPEN | Oracle/source trust outside the OAC-011 read-only pins remains open. |
| T02 | PASS | PRESERVED | Two-child coordinator still completes. |
| T03 | FAIL | RESIDUAL OPEN | Full DAG contract completeness remains open and is not an OAC-011 blocker. |
| T04 | PASS | PRESERVED | Active/bucket checkpoint property unchanged. |
| T05 | NOT TESTED | NOT TESTED | No actual cognitive team. |
| T06 | NOT TESTED | NOT TESTED | No real inference; RAM below 8 GiB. |
| T07 | PASS | PRESERVED | Donor recovered again; still CHECKED_NOT_QUALIFIED. |
| T08 | PASS | PRESERVED | Scoped stagnation/switch regressions rerun. |
| T09 | PASS | PRESERVED | Reuse selection regressions rerun. |
| T10 | PASS | PRESERVED | Changed contract still refused. |
| T11 | PASS | PRESERVED | Self-approval rejection unchanged. |
| T12 | PASS | PRESERVED | Contradictory review tests rerun. |
| T13 | NOT TESTED | NOT TESTED | No full actual counterexample loop. |
| T14 | FAIL | TRAINING PRESERVED | PR05 training corrections kept. INTEGRATE persistence remains a write-DAG residual, not an OAC-011 read-only blocker. |
| T15 | NOT TESTED | NOT TESTED | No real stop/restart of the full loop. Bridge STOP is tested in isolation. |
| T16 | PASS | PRESERVED | Git head unchanged on the isolated coordinator fixture. |
| T17 | NOT TESTED | NOT TESTED | No crash after Git commit. |
| T18 | FAIL | RESIDUAL OPEN | Git/queue atomicity remains open. Bridge STOP/revoke/replay are scoped to review consume. |
| T19 | FAIL | PRODUCER BRIDGE, PENDING IQ | Server snapshot, persisted receipt and F2 readback implemented for the read-only attempt. Native F2 is not independently qualified. |
| T20 | PASS | PRESERVED | OAC-011 prepared, not admitted. |
| T21 | FAIL | RESIDUAL OPEN | Oracle authority remains open outside this read-only bridge. |
| T22 | FAIL | RESIDUAL OPEN | Native concurrent/recovery of Git/queue remains unqualified. Bridge concurrency/recovery tested in isolation. |
| T23 | PASS | PRESERVED | Textual ACCEPT still refused. Authenticated server path implemented; real VEGETA transport not executed. |

Preserve the 11 independent PASS results and the T14 training corrections.
