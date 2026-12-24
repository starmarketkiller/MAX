# OAC PR03 producer handoff for VEGETA

Verdict requested: independent qualification of the successor. This file is a producer delivery only. It is not a VEGETA qualification, not an activation, and not a promotion.

## Frozen predecessors

- OAC-01 worktree: `C:\Users\User\ClaudeWork\NEXUS_OAC01`
- OAC-01 commit: `78925ab84525ee92b35fd5bceec35e8ea7217711`
- PR02 worktree: `C:\Users\User\ClaudeWork\NEXUS_OAC02`
- PR02 commit: `381462802b468c67dfa30ca69929205dcf195683`
- PR02 tree: `6283dd5cb1b0686e9ebbc6177b232d2fc3ea5bf9`
- PR #82 left unmerged. Both predecessors left unmodified.

## Successor

- Worktree: `C:\Users\User\ClaudeWork\NEXUS_OAC03`
- Branch: `cursor/oac-pr03-a146`
- Parent: `381462802b468c67dfa30ca69929205dcf195683`
- Implementation commit: `c51fb056ac4622ac59b4a5152716b0b03a2f6f61`
- Implementation tree: `1a6df49b96170ca8e95a1581691b05c41edcefe0`

## VEGETA PR02 IQ01 reference

PARTIAL / CHANGES_REQUIRED. Matrix: 10 circumscribed PASS, 8 FAIL, 5 NOT TESTED.

P0: PR02-IQ-ORACLE-01, PR02-IQ-DEPENDENCY-01, PR02-IQ-FENCE-01, PR02-IQ-VEGETA-01.
P1: PR02-IQ-EVIDENCE-02, PR02-IQ-REUSE-01.

## Producer corrections

- Untrusted oracles are sealed with the existing receipt key and bound to mission, function and tests digest. A descriptive issuer without MAC is refused. Catalog copies keep the MAC so consumption can revalidate.
- Inbox reconciliation compares the admitted contract, not the mission id alone.
- Dependency unlock recomputes current artifact bytes, spec, tests, oracle, attempt and recorded claim. A later claim needs a recorded takeover lineage.
- Takeover is a compare-and-swap of the current claim token inside the TaskQueue write transaction, including an expired lease.
- STOP, delegation, lease and claim are rechecked together at the effect boundary.
- Trading `independent_qualification_ok` refuses a textual VEGETA ACCEPT. Native review stays PENDING/CLOSED.
- Knowledge SUCCESS requires a verifiable receipt. Donor recovery records CHECKED_NOT_QUALIFIED.
- Evidence and cycle reports bind run id and report path. Alternate recovery report selection was removed.

## VEGETA transport

Existing `vegeta_transport` is MANUAL preparation, `sent=false`, `native_transport=false`. No authenticated independent transport is available. The gate stays closed. Owner intervention: provide an authenticated VEGETA transport with OID pin, scope, attempt, claim and report digest. No credentials were invented.

## Tests run by the producer

`python -m unittest server.tests.test_oac_pr03 server.tests.test_oac01 server.tests.test_minimum_autonomy_01 server.tests.test_minimum_autonomy_02 server.tests.test_minimum_autonomy_03 server.tests.test_delegated_autonomy_01`

Discovered: 30 OAC (18 previous + 12 PR03) + 22 delegated + 72 MA = 124. Producer result: OK, 1 skipped (`test_t05_t06_real_team_and_inference`).

Native tests not forced: free RAM 7.76 GiB, below 8 GiB. MT5, MetaTester, Ollama and other agents were left untouched.

## Isolated proofs

- Read-only Knowledge/fixture proof: `OAC_PR03_EVIDENCE/readonly_report.json`. Mission OAC-011 remained PREPARED_NOT_ADMITTED. 0 inferences. No generated-code commit.
- Dependent recovery proof: `OAC_PR03_EVIDENCE/dependent_report.json`. Receipt verified, checkpoint restored, old claim refused, takeover recorded. Native confirmation remains PENDING.
- Donor recovery: `OAC_PR03_EVIDENCE/recovery_report.json`. Donor SHA matched. Outcome CHECKED_NOT_QUALIFIED. 4/4 tests, 6/6 oracle, 0 inferences.

These are deterministic isolated proofs, not authentic cognitive collaboration and not independent qualification.

## Prepared, not admitted

- `server/jarvis_v1/minimum/missions/prepared/OAC_PR03_READONLY_KNOWLEDGE_01.json`
- `server/jarvis_v1/minimum/missions/prepared/CT_SEGMENT_BARSTORE_STRUCT_01.json`
- Preserved: `CT_SYNTHETIC_VERTICAL_01.json` sha256 `4decb3c5e332ec07e8d09d27d9edf09e455bbf7d5ad441b9d4be6d37e40f6f6e`

Chart segment pins: CC04 structmap2 `0963c256afd1b2e6bbad636d3a8dd592262174c5fc068be9857ffed9adff6147`, H1_A bar_store `e89832f1cc9f9f8ae24c85dbf758aecb1b9005dc9a3c41d535531ffaabcfe3cf`. Full DAG not executed. Risk Shield Python remains planned.

## Matrix for independent review

Preserve PR02 circumscribed PASS: T02 T04 T07 T08 T09 T10 T11 T12 T16 T20.

Producer closed local controls for T01 T03 T14 T18 T19 T21 T22 T23. Independent requalification is VEGETA's.

Still NOT TESTED as native/authentic: T05 T06 T13 T15 T17.

A local passing test is not an independent qualification.
