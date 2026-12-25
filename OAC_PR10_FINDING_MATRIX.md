# OAC PR10 finding matrix

Producer delivery only. Not an independent qualification.

| Finding | Producer status | Evidence |
|---|---|---|
| PR09-IQ-RECOVERY-CAS-01 | Closed on successor, pending IQ | Frozen PR09 repro: two real processes both acquired the same token. PR10 takeover CAS checks previous owner, generation, token and dead eligibility inside the write. Recovery rotates the executor fence and keeps the logical claim. Two real recoverers yield one holder, one completion and one lineage. An obsolete fence cannot complete. |
| PR09-IQ-AUTHORITY-EFFECT-01 | Closed on the existing VEGETA delegation path, pending IQ | Commit point holds the authority lock and the delegation-store lock, then rechecks STOP, owner grant, delegation revocation/expiry, fence and consumed review before `COMPLETED`. Revocation or STOP before that point prevents the effect. Admission TTL must be finite and at most 3600 seconds. Session review cannot authorize the first-mission effect. |
| F2 diagnostic | Preserved | App-route fixture F2 remains `execution_authorized=false`. |
| PR09 cycle | Preserved | `test_oac_pr09` 7/7. |
| T14 | Preserved | Coordinator probe: two children `VERIFIED_TRAINING`, Git HEAD unchanged. |
| Frozen baselines | Preserved | OAC01 `78925ab8`, OAC08 `68af2dcc`, OAC09 `a44ba140` unmodified. |

Residuals: real VEGETA authentication, real OWNER admission, session-path first-mission effect, write DAG, Git operational write, native AppContainer, trading.
