# VEGETA admission procedure — OAC PR06

This procedure is prepared only. It is not executed. No credential is invented. No identity is simulated as proof of real authentication.

## Endpoint now present

- `POST /api/jarvis/minimum/independent-review`
- `POST /api/jarvis/minimum/independent-review/consume`
- `GET /api/jarvis/minimum/independent-review/f2`

The server derives OID, mission, task, attempt, claim, contract, artifact and report. A caller snapshot is ignored. Reviewer admission reuses `principal_admission.admit_from_session` or `service_delegation.admit_from_delegation`. Session reviewers must be on `review_allowlist.json`. Service reviewers must be `vegeta`. Owner, implementer and task-claim admission are refused. STOP, expiry and revocation are rechecked at submit and consume. Replay of the same decision is idempotent. A conflicting second decision is refused. F2 reads the persisted decision and individual receipt for the same attempt.

OAC-011 remains `PREPARED_NOT_ADMITTED`. Global native review remains `PENDING` / `CLOSED`.

## Minimum owner intervention, after independent qualification

Do this only after VEGETA independently qualifies this successor and the owner explicitly authorizes the grant.

1. Authenticate as the configured owner through the existing session path. Do not paste a password or token into chat.
2. Admit a distinct reviewer by one existing route:
   - session of a real authenticated user who is not the owner and not the implementer, listed in the review allowlist, kind `independent_review`;
   - `service_delegation.issue` from the live owner session, `service_id=vegeta`, kinds `independent_review`, short TTL, then `admit_from_delegation`.
3. Do not use `admit_from_claim`.
4. Present the server-generated packet for the same OAC-011 attempt.
5. Submit, consume and read back F2 for that attempt.
6. Keep OAC-011 unadmitted until that independent review exists and the owner authorizes admission.

No Git write, Knowledge promotion, generated-code execution, holdout, MQL5, premium spend, merge, or automatic admission is part of this grant.
