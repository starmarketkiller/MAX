# OAC-01 producer handoff

Verdict: producer candidate only. Not independently qualified. Not activated. Not promoted.

## Baseline

- Repository: NEXUS_FCC01
- Branch of origin: integration/delegated-autonomy-01
- Parent commit: d0bc9861d930e43a1c91871eb6a4fd607e3c8bd9
- Parent tree: 91c7909c7cf5817e956c6f3dc1aba8df8a7a8b8a
- Isolated worktree: C:\Users\User\ClaudeWork\NEXUS_OAC01
- Candidate branch: cursor/oac-01-a146
- FCC01 checkout remained clean at the baseline after the candidate was created.

## What changed

The existing minimum loop now admits a bounded DAG of dependent microtasks on the existing TaskQueue. Inbox specs are validated before any reference or test runs. Untrusted references and tests run only through the existing AppContainer path, and the hidden oracle must be supplied independently. Dependency receipts unlock a child only after the prerequisite is verified. Review, receipt, integration, knowledge provenance, STOP and delegation checks stay on the existing controls.

## Tests

Command, from the candidate worktree:

`python -m unittest server.tests.test_oac01 server.tests.test_minimum_autonomy_01 server.tests.test_minimum_autonomy_02 server.tests.test_minimum_autonomy_03 server.tests.test_delegated_autonomy_01`

Result: 111 tests, OK, 1 skipped. The skipped case is the optional real-inference unit flag; the real cycle was run separately.

## Demonstration

Isolated state: C:\Users\User\ClaudeWork\NEXUS-RESEARCH\OAC01_EVIDENCE

- Delegation DLG-2d35e66584f2, premium budget 0
- OAC-001, two dependent children, real local models, INTEGRATE
- Demo commits: 7a49153 (OAC-001-C1), a3d9c3c (OAC-001-C2)
- Correction observed: add_one and sub_one first failed the hidden oracle because bool is a subclass of int; agent-b patched both
- Model switch observed: qwen2.5:3b-instruct stalled, gemma3:4b was used, ministral-3:3b produced the verified patch
- TeamExchange recorded 23 TEAM_MESSAGE events
- OAC-002 was planned as the next eligible mission and ran, then quarantined ATTEMPTS_EXHAUSTED
- Wall time 1620.5 s, premium calls 0
- Native VEGETA review remained PENDING

## Open findings

- OAC-002 did not reach a verified candidate in the demonstration. The next-mission step ran; the mission itself did not qualify.
- Live interruption and restart were not repeated after the successful OAC-001 run. Restart identity is covered by the deterministic T04 test.
- Peak RAM was not separately metered.
- Chart OAC-001 follow-up remains blocked on exact CC04 and Chart candidate pin reconciliation. No Chart, MQL5, holdout or market-data access was performed.
- Design register 12 was not present as a saved file; Design 13 records it as an unsaved conceptual draft.
- No independent qualification of baseline d0bc9861 was found.

## Activation

Activation remains behind the existing owner delegation and independent essential-controls gate. This packet does not simulate a VEGETA verdict.
