# OAC PR08 producer handoff for VEGETA

Verdict requested: independent qualification of the successor. This file is a producer delivery only. It is not a VEGETA qualification, not an activation, and not a promotion.

## Frozen predecessor

- Worktree: `C:\Users\User\ClaudeWork\NEXUS_OAC07`
- Branch: `cursor/oac-pr07-a146`
- Commit: `2d2a634631ca41aa0a99c660680fb4de6e9fe7f3`
- Tree: `33835a631e03f839ccc4fa70fdb07c46dd07c13c`
- Left unmodified. PR #87 unmerged.

## Successor

- Worktree: `C:\Users\User\ClaudeWork\NEXUS_OAC08`
- Branch: `cursor/oac-pr08-a146`
- Parent: `2d2a634631ca41aa0a99c660680fb4de6e9fe7f3`
- Implementation commit: `3058c3a1a3d785a8f3ce5d8df0e2a4f9bea799c7`
- Implementation tree: `7a2f53a2937ef53607347714720544255a831822`

## VEGETA PR07 IQ01 reference

Substantial targeted progress. Authenticated mission activation CHANGES_REQUIRED. Production BLOCKED.

P0: PR07-IQ-ADMIT-01, PR07-IQ-FINALIZE-01, PR07-IQ-DRIVER-01, and F2 reader scope from PR06-IQ-F2-01.

## Producer corrections

- Explicit owner admission is required before queue, prepare, donor I/O or coordinator execution. The grant is bound to mission, task, tenant, immutable contract, donor pins and candidate Git OID. Catalog status stays `PREPARED_NOT_ADMITTED`.
- Submit no longer accepts a missing owner grant or a hardcoded approval marker. Integrity verifies the admission MAC.
- Completion writes an intent, revalidates STOP, admission, claim, consume and reviewer, then transitions the queue, then writes the terminal record. Reconcile takes the review lock and cannot complete a partial intent while STOP or authority is invalid.
- Consume continues through the existing coordinator. No second orchestrator.
- F2 requires an authenticated reader scoped to mission, tenant and attempt. Historical readback after COMPLETED remains diagnostic.
- Isolated fixture cycle and the real `app.py` routes were exercised with fixture principals. Those principals are not real VEGETA or OWNER authentication.

## OAC-011

Prepared, not admitted. Isolated cycle: queue → coordinator → artifact → fixture review → consume → coordinator completion → F2 diagnostic → COMPLETED_READ_ONLY. Real owner admission was not executed. Real VEGETA authentication was not executed.

## Residuals not declared closed

- Write DAG, general oracle and Git integration
- Real VEGETA authentication
- Real OAC-011 owner admission
- Native AppContainer proofs, RAM below 8 GiB

## Owner intervention

See `OAC_PR08_VEGETA_ADMISSION.md`. Do not invent credentials. Do not admit OAC-011 before independent qualification and explicit owner authorization.
