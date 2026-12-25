# OAC PR09 finding matrix

Producer delivery only. A local passing test is not an independent qualification.

Baseline: PR08 `68af2dcc0a394c5b4790dc53ae8efbe86fd2025e`. PR #88 unmerged.

| Finding | PR08 IQ01 | PR09 producer status | Evidence |
|---|---|---|---|
| PR08-IQ-OWNER-LIFECYCLE-01 | P0 OPEN | PRODUCER CLOSED, PENDING IQ | Stable grant_id, expiry, revocation, separate claim binding. Real app admission and revoke routes. Integrity survives bind. |
| PR08-IQ-PRECLAIM-01 | P0 OPEN | PRODUCER CLOSED, PENDING IQ | Unclaimed prepare refuses `LIVE_CLAIM_REQUIRED` before donor read. |
| PR08-IQ-TERMINAL-01 | P0 OPEN | PRODUCER CLOSED, PENDING IQ | Terminal success only with authentic receipt, same attempt and decision. Missing proof is refused. Reconcile is idempotent. |
| PR08-IQ-REVIEW-LIFETIME-01 | P0 OPEN | PRODUCER CLOSED, PENDING IQ | Effect revalidates session expiry/scope and delegation claim, attempt, tenant, revocation and STOP. |

## Isolated proofs

| Proof | Producer result | Note |
|---|---|---|
| PR09 targeted | PASS isolated | Grant lifecycle, preclaim, terminal receipt, review lifetime, simulated resume, real process death resume. |
| PR08/PR07/PR06/PR05 retained | PASS isolated | F2 diagnostic and prior targeted results preserved. |
| Isolated fixture cycle | PASS isolated | PR08 cycle preserved. Not real VEGETA authentication. |
| Real `app.py` routes | PASS isolated | Fixture owner JWT admission, review, consume, F2, revoke. Not real OWNER authentication. |
| T14 coordinator probe | PASS isolated | Two children VERIFIED_TRAINING. Git HEAD unchanged. |
| Native AppContainer | NOT RUN | Free RAM below 8 GiB. |

OAC-011 remains `PREPARED_NOT_ADMITTED`. Real VEGETA authentication was not executed. Real owner admission was not executed.
