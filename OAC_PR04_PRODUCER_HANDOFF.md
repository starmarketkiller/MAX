# OAC PR04 producer handoff for VEGETA

Verdict requested: independent qualification of the successor. This file is a producer delivery only. It is not a VEGETA qualification, not an activation, and not a promotion.

## Frozen predecessor

- Worktree: `C:\Users\User\ClaudeWork\NEXUS_OAC03`
- Branch: `cursor/oac-pr03-a146`
- Commit: `ca5ceac2d985d6304ea07d5d05f332d69dfa4cf2`
- Tree: `508e72368acdd4f7ad45e1b55e81de741ecb2c25`
- Left unmodified. PR #83 unmerged.

## Successor

- Worktree: `C:\Users\User\ClaudeWork\NEXUS_OAC04`
- Branch: `cursor/oac-pr04-a146`
- Parent: `ca5ceac2d985d6304ea07d5d05f332d69dfa4cf2`
- Implementation commit: `9021cc6880331263c054df04f161be638c2ed1b7`
- Implementation tree: `8d27826045d021d298a89c07d61f357eac8e4878`

## VEGETA PR03 IQ01 reference

PARTIAL / CHANGES_REQUIRED. 11 scoped PASS, 7 FAIL, 5 NOT TESTED.

Blocking regression: PR03-IQ-DEPENDENCY-01. Independent probe on frozen PR03: `NOMINAL_PRIOR_CHILD_ACTIVE False`, `NOMINAL_PRIOR_CHILD_BUCKETED True`.

## Before / after

Same independent probe, producer rerun:

- Before, frozen PR03: ACTIVE False, BUCKETED True
- After, PR04 successor: ACTIVE True, BUCKETED True

The gate was not weakened: forged/mismatched persisted artifacts and changed contracts are still refused.

## Producer corrections

- T14: dependency lookup recovers the ACTIVE child or its bucket; receipt is bound to persisted verified bytes when present, current contract, attempt and claim.
- T01/T19: Knowledge SUCCESS verifies the receipt against expectations recomputed from current artifacts, not from the receipt itself.
- T03/T21: catalog reconcile compares module, signature, rules, imports and tests. Untrusted oracles require a live owner session from existing `minimum.auth`, plus MAC, tests and contract digest.
- T18/T22: CAS preserved. Takeover eligibility (state, lease, dead holder) is checked inside the queue write. Git/queue remain separate stores; reconciliation is explicit.
- T23 preserved: textual ACCEPT still refused. Native ingress reuses `AdmittedPrincipal` and stays CLOSED without an admitted distinct VEGETA reviewer.

## OAC-011

Prepared, not admitted. Isolated read recovered the immutable donor evidence without pre-writing Knowledge. Local receipt and F2 readback are integrity checks, not independent review.

## Chart–Trading

OAC-012 and the five pins preserved. Fixture reused from CT27, not the historical BarStore constructor. Segment remains PREPARED_NOT_ADMITTED.

## Tests

`python -m unittest server.tests.test_oac_pr04 server.tests.test_oac_pr03 server.tests.test_oac01 server.tests.test_delegated_autonomy_01 server.tests.test_minimum_autonomy_01 server.tests.test_minimum_autonomy_02 server.tests.test_minimum_autonomy_03`

Producer result: 134 discovered, OK, 1 skipped. Native proofs not forced.

## Owner intervention

Admit a distinct VEGETA reviewer through existing `principal_admission`. Do not invent credentials. Do not admit OAC-011 or OAC-012 before independent qualification and explicit owner authorization.
