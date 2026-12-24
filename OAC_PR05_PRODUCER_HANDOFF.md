# OAC PR05 producer handoff for VEGETA

Verdict requested: independent qualification of the successor. This file is a producer delivery only. It is not a VEGETA qualification, not an activation, and not a promotion.

## Frozen predecessor

- Worktree: `C:\Users\User\ClaudeWork\NEXUS_OAC04`
- Branch: `cursor/oac-pr04-a146`
- Commit: `98f890411e5b4d07da3f76ab46531d7d9f8b0e97`
- Tree: `65b5dbf2200529f93b17d41dc68971c236734957`
- Left unmodified. PR #84 unmerged.

## Successor

- Worktree: `C:\Users\User\ClaudeWork\NEXUS_OAC05`
- Branch: `cursor/oac-pr05-a146`
- Parent: `98f890411e5b4d07da3f76ab46531d7d9f8b0e97`
- Implementation commit: `f8b1cfaf1594e5d1f6f1c5e163d0a7b41693cd69`
- Implementation tree: `edf01663d172b3a23319ac51c7148281338f90b9`

## VEGETA PR04 IQ01 reference

PARTIAL / CHANGES_REQUIRED. 11 scoped PASS, 7 FAIL, 5 NOT TESTED.

Blocking finding: PR04-IQ-DEPENDENCY-02. Independent coordinator on frozen PR04: `PREREQ_WRONG_RECORD_ATTEMPT True`, `PREREQ_AFTER_MISSING_FIXTURE_FILE True`.

## Before / after

Same independent coordinator probe:

- Before, frozen PR04: wrong recorded attempt True, missing persisted artifact True, nominal two-child True
- After, PR05 successor: wrong recorded attempt False, missing persisted artifact False, nominal two-child True
- After, persisted files include `receipt_OAC-IQ04-C1.json` and `receipt_OAC-IQ04-C2.json`

## Producer corrections

- T14: persisted artifact is mandatory; checkpoint fallback removed; recorded, checkpoint and receipt attempts must be equal; each child keeps a distinct persisted receipt; claim and lineage checks preserved.
- Authenticated review: `accept_native_review` reuses `AdmittedPrincipal`, `admit_from_session` and `service_delegation`. Owner, implementer, task-claim and non-vegeta services are refused. Decision is persisted and read back for the same attempt.
- OAC-011: prepared read-only mission now pins both code hash and original source-byte hash. Isolated path reads the immutable donor, writes an artifact, refuses review without an admitted principal, issues a local receipt and reads it back. Mission remains unadmitted.

## Residuals not declared closed

- PR04-IQ-ORACLE-01
- PR04-IQ-EVIDENCE-01
- PR04-IQ-FENCE-01
- Git/queue atomicity, recovery and concurrency
- Real VEGETA authentication and native F2
- OAC-011 admission

## Tests

142 discovered, 139 selected, 138 PASS, 1 skipped, 3 native proofs not run. RAM was below 8 GiB.

## Owner intervention

The review endpoint is implemented and fixture-verified. Real owner grant is deferred until independent qualification. See `OAC_PR05_VEGETA_ADMISSION.md`. Do not invent credentials. Do not admit OAC-011 before independent qualification and explicit owner authorization.
