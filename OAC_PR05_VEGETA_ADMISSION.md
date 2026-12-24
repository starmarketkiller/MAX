# VEGETA admission procedure — OAC PR05

This procedure is prepared only. It is not executed. No credential is invented. No identity is simulated as proof of real authentication.

## Current state

- `accept_native_review` now accepts only an `AdmittedPrincipal` that revalidates with `check(full=True)`.
- Owner, implementer, task-claim admission, and any service other than `vegeta` are refused.
- Review scope must be `independent_review`.
- Binding required: OID, mission, task, attempt, claim, contract, artifact, report.
- Current provenance must match the packet.
- Expiry and revocation are rechecked at the source.
- The independent decision is persisted to `independent_reviews.jsonl` with a local HMAC and read back for the same attempt.
- A textual ACCEPT confers no authority.
- Global native review remains `PENDING` / `CLOSED`.
- OAC-011 remains `PREPARED_NOT_ADMITTED`.

## What is not real authentication

Isolated tests may mint a synthetic owner session and an isolated `vegeta` delegation to verify wiring. That fixture is not a real VEGETA identity, not a production grant, and not independent qualification.

## Minimum owner intervention, after independent qualification of this endpoint

Do this only after VEGETA independently qualifies the successor and the owner explicitly authorizes the grant.

1. Authenticate as the configured owner through the existing session path. Do not paste a password or token into chat.
2. Admit a distinct reviewer by one of these existing routes:
   - `principal_admission.admit_from_session` for a real authenticated user who is not the owner and not the implementer, with requested kind `independent_review`.
   - `service_delegation.issue` from the live owner session, `service_id=vegeta`, kinds `independent_review`, bounded TTL, then `admit_from_delegation` with the opaque secret held by VEGETA.
3. Do not use `admit_from_claim`. That path derives the owner and cannot be an independent reviewer.
4. Present the server-generated review packet bound to OID, task, attempt, claim, contract, artifact and report of the same read-only OAC-011 attempt.
5. Persist the decision through `accept_native_review` and read back the same attempt.
6. Keep OAC-011 unadmitted until that independent review exists and the owner authorizes admission.

No Git write, Knowledge promotion, generated-code execution, holdout, MQL5, premium spend, or merge is part of this grant.
