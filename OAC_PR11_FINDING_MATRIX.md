# OAC PR11 finding matrix

Producer delivery only. Not an independent qualification. Certified maturity remains 34/100.

| Finding | Producer status | Evidence |
|---|---|---|
| PR10-IQ-TERMINAL-RECOVERY-01 | Closed on successor, pending IQ | Interruption after queue `COMPLETED` recovers one historical receipt from commit evidence. Replay is idempotent. Missing intent is not reconstructed. |
| PR10-IQ-TERMINAL-GRANT-01 | Closed on successor, pending IQ | Commit binds grant, decision, claim, attempt and fence in `minimum_result`. A later revocation does not erase the historical receipt and does not grant a new permission. |
| PR10-IQ-STOP-LINEARIZATION-01 | Closed for acknowledged STOP, pending IQ and semantic ratification | Mobile STOP writes the request immediately, then acknowledges only under the existing OAC authority lock. Commit rechecks STOP immediately before queue transition. Raw STOP remains a cooperative request, not an instantaneous fence. |
| Historical receipt vs current authority | Separated | `present_readonly_result` and F2 return `execution_authorized=false`. A committed receipt is readable after later revoke or STOP. |
| Expiry at effect boundary | Rechecked at commit | Delegation expiry before commit leaves the queue not `COMPLETED`. |
| Jarvis → VEGETA → F2 → Jarvis | Wired on existing transports | Existing review, consume, F2 and new authenticated result readback. Fixture identity is not real VEGETA authentication. |
| OpenJarvis Release 07 | Raccordo read-only, not activated | `openjarvis_bridge.readonly_chain_view`. Installer `--check` remains `RELEASE05_BASELINE`, port 8000 occupied, no launch. |
| PR10 65 tests and T14 | Preserved | PR03–PR10 65/65. T14 two children `VERIFIED_TRAINING`, Git HEAD unchanged. |

Residuals: real OWNER admission, real VEGETA authentication, Release 07 cutover, original atomic maturity rubric, write DAG, trading, native AppContainer.
