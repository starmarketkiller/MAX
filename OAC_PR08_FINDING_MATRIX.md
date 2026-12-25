# OAC PR08 finding matrix

Producer delivery only. A local passing test is not an independent qualification.

Baseline: PR07 `2d2a634631ca41aa0a99c660680fb4de6e9fe7f3`. PR #87 unmerged.

| Finding | PR07 IQ01 | PR08 producer status | Evidence |
|---|---|---|---|
| PR07-IQ-ADMIT-01 | P0 OPEN | PRODUCER CLOSED, PENDING IQ | Owner session admission is required before queue, prepare and donor I/O. Grant is bound to mission, claim, contract, donor pins and Git OID. Unadmitted prepare refuses before donor read. Catalog remains `PREPARED_NOT_ADMITTED`. |
| PR07-IQ-FINALIZE-01 | P0 OPEN | PRODUCER CLOSED, PENDING IQ | Completion revalidates STOP, admission, claim, consume and reviewer. Intent is written before queue transition. STOP and revocation block reconcile. Replay after COMPLETED is idempotent. |
| PR07-IQ-DRIVER-01 | P0 OPEN | PRODUCER CLOSED, PENDING IQ | Consume continues through the existing coordinator. Isolated `app.py` consume completed the read-only attempt. No second orchestrator. |
| PR06-IQ-F2-01 | P0/P1 residual | PRODUCER CLOSED, PENDING IQ | F2 GET requires an authenticated owner or scoped reviewer for mission, tenant and attempt. Generic users and strangers are refused. F2 remains diagnostic. |

## Isolated proofs

| Proof | Producer result | Note |
|---|---|---|
| PR08 targeted | PASS isolated | Unadmitted refuse, owner/claim bind, consume-to-complete, STOP after intent, revocation, F2 scope. |
| PR07 R01-R09 | PASS isolated | Fixture owner admission is labeled. Not real OWNER admission. |
| PR06/PR05 retained | PASS isolated | Review bridge and T14 artifact checks preserved. |
| Isolated fixture cycle | PASS isolated | Consume now finishes through the coordinator. F2 after consume is authenticated. |
| Real `app.py` routes | PASS isolated | TestClient against real submit/consume/F2. Fixture JWT and fixture delegation. Not real VEGETA authentication. |
| T14 coordinator probe | PASS isolated | Two children VERIFIED_TRAINING. Git HEAD unchanged. Scripted model/oracle, not native. |
| Native AppContainer | NOT RUN | Free RAM below 8 GiB. |

OAC-011 remains `PREPARED_NOT_ADMITTED`. Real VEGETA authentication was not executed. Real owner admission was not executed.
