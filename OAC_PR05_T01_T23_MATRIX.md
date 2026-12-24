# OAC PR05 producer matrix T01–T23

Producer delivery only. A local passing test is not an independent qualification.

Independent PR04 IQ01 remains the last qualification: 11 scoped PASS, 7 FAIL, 5 NOT TESTED.

| ID | Independent PR04 | PR05 producer status | Note |
|---|---|---|---|
| T01 | FAIL | RESIDUAL OPEN | Oracle/source trust and checkpoint fallback for success evidence not fully closed. |
| T02 | PASS | PRESERVED | Two-child coordinator still completes on the isolated fixture. |
| T03 | FAIL | RESIDUAL OPEN | Contract completeness and source authority not fully closed. |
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
| T14 | FAIL | PRODUCER CLOSED, PENDING IQ | Persisted artifact and per-child receipt now mandatory; recorded/checkpoint/receipt attempts must match. Coordinator cycle preserved. |
| T15 | NOT TESTED | NOT TESTED | No real stop/restart. |
| T16 | PASS | PRESERVED | Git head unchanged on the isolated coordinator fixture. |
| T17 | NOT TESTED | NOT TESTED | No crash after Git commit. |
| T18 | FAIL | RESIDUAL OPEN | Git/queue atomicity and recovery remain unqualified. |
| T19 | FAIL | RESIDUAL OPEN | Native F2 and independent authenticity not complete. Isolated receipt readback is not native F2. |
| T20 | PASS | PRESERVED | OAC-011 prepared, not admitted; now pins code and source-byte hashes. |
| T21 | FAIL | RESIDUAL OPEN | Oracle authority and expectation provenance remain incomplete. |
| T22 | FAIL | RESIDUAL OPEN | Native concurrent/recovery cross-store fencing unqualified. |
| T23 | PASS | PRESERVED | Textual ACCEPT still refused. Authenticated ingress implemented; real VEGETA transport not executed. |

Preserve the 11 independent PASS results. Do not count producer T14 closure as independent qualification.
