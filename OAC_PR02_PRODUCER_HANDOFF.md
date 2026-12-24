# OAC PR02 producer handoff for VEGETA

Verdict requested: independent qualification of the successor. This file is a producer delivery only. It is not a VEGETA qualification, not an activation, and not a promotion.

## Frozen predecessor

- Worktree: `C:\Users\User\ClaudeWork\NEXUS_OAC01`
- Branch: `cursor/oac-01-a146`
- Commit: `78925ab84525ee92b35fd5bceec35e8ea7217711`
- Tree: `75c485d26926be69b95482d3bf5a8d45fc461605`
- Parent: `d0bc9861d930e43a1c91871eb6a4fd607e3c8bd9`
- Left unmodified.

## Successor

- Worktree: `C:\Users\User\ClaudeWork\NEXUS_OAC02`
- Branch: `cursor/oac-pr02-a146`
- Parent of successor: `78925ab84525ee92b35fd5bceec35e8ea7217711`
- Commit: `793f4b4a7031da1146627eb0b97b458e2de6f439`
- Tree: `926878f6529f1559e515d35b0a8280f0cde96f94`

## VEGETA OAC-01 reference

PROGRESSO REALE, PARTIAL, CHANGES_REQUIRED. 107 distinct PASS, 1 SKIP, 3 native tests excluded for RAM, 7 circumscribed PASS, 11 FAIL, 5 NOT TESTED.

P0: OAC01-IQ-ADMISSION-01, OAC01-IQ-FENCE-01, OAC01-IQ-VEGETA-01.
P1: OAC01-IQ-EVIDENCE-01, OAC01-IQ-CONTRACT-01.

## Producer corrections

- Full DAG prevalidation before confinement or catalog write. Later hostile children are refused before the first child is confined.
- Untrusted specs cannot carry oracle cases. Oracles come from `oracle_inbox` with an issuer distinct from implementer identities.
- Consumption re-validates every child, path, import and oracle before any microtask effect.
- Prerequisite unlock requires a still-verifiable receipt, not a checkpoint outcome alone.
- STOP, delegation and claim are rechecked at the Git effect boundary. Unreadable index fails closed.
- Takeover re-reads the claim token and refuses a lost race.
- Native VEGETA status stays PENDING/CLOSED. A local ACCEPT string is ignored.
- APPROVE with contradictory issues is incompatible. A new counterexample is not treated as a specification contradiction.
- Preservation keys include the contract digest. Knowledge records per-child hashes.
- Identical failed code on the same stage is not re-verified. Donor reuse recovers a previously verified function after a fresh check.
- OAC-002 recovered from donor `54a52eb9d6b1000e960564a73728126a5cd3187f5311a1fe9b7a211d2a3a9967` with explicit bool/int contract, 4 confined tests, 6 oracle cases, 0 inferences.

## Tests run by the producer

`python -m unittest server.tests.test_oac01 server.tests.test_minimum_autonomy_01 server.tests.test_minimum_autonomy_02 server.tests.test_minimum_autonomy_03 server.tests.test_delegated_autonomy_01`

Result: 112 tests, OK, 1 skipped (`test_t05_t06_real_team_and_inference`).

Not re-run: the three native tests VEGETA excluded, because free RAM stayed under 8 GiB. Real local inference cycle not repeated.

## Evidence

`C:\Users\User\ClaudeWork\NEXUS-RESEARCH\OAC_PR02_EVIDENCE`

Prepared Chart-Trading DAG: `server/jarvis_v1/minimum/missions/prepared/CT_SYNTHETIC_VERTICAL_01.json`. Not admitted. Not executed.

Native VEGETA gate remains CLOSED. Minimum next intervention: an authenticated VEGETA transport with OID pin, scope, attempt, claim and report digest. No simulated connection was added.
