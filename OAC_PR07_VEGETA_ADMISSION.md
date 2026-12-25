# VEGETA admission procedure — OAC PR07

This procedure is prepared only. It is not executed. No credential is invented. No identity is simulated as proof of real authentication.

It is subordinate to a new independent qualification of this successor.

## Endpoint now present

- `POST /api/jarvis/minimum/independent-review`
- `POST /api/jarvis/minimum/independent-review/consume`
- `GET /api/jarvis/minimum/independent-review/f2`

The server derives donor OID, candidate Git OID, mission, task, tenant, attempt, live claim, contract, artifact and report. A caller snapshot is ignored. Reviewer admission reuses `principal_admission.admit_from_session` or `service_delegation.admit_from_delegation` with the authoritative TaskQueue. Session reviewers must be listed in `review_allowlist.json` for the exact task, tenant and `independent_review` scope. Service reviewers must be `vegeta` with a task-bound grant for the current claim and attempt. Owner, implementer and task-claim admission are refused. STOP, expiry, revocation and live claim are rechecked at submit, consume and read-only completion. F2 is diagnostic and does not authorize execution.

OAC-011 remains `PREPARED_NOT_ADMITTED`. Global native review remains `PENDING` / `CLOSED`.

## Minimum owner intervention, after independent qualification

Do this only after VEGETA independently qualifies this successor and the owner explicitly authorizes the grant.

1. Authenticate as the configured owner through the existing session path. Do not paste a password or token into chat.
2. Queue OAC-011 through `loop.submit_readonly_oac011` and let the existing coordinator claim it. This is not catalog admission.
3. Admit a distinct reviewer by one existing route:
   - session of a real authenticated user who is not the owner and not the implementer, listed for the exact task, tenant and `independent_review` scope;
   - `service_delegation.issue` from the live owner session, `service_id=vegeta`, kinds `independent_review`, short TTL, `queue`, current `task_id` and `claim_token`, then `admit_from_delegation` with the same queue.
4. Do not use `admit_from_claim`. Do not issue an unbound grant.
5. Present the server-generated packet for the same OAC-011 attempt.
6. Submit, consume and read back F2 for that attempt. Confirm F2 remains diagnostic.
7. Complete the read-only attempt only after consume, with the live claim still held.
8. Keep OAC-011 unadmitted until that independent review exists and the owner authorizes admission.

No Git write, Knowledge promotion, generated-code execution, holdout, MQL5, premium spend, merge, or automatic admission is part of this grant.
