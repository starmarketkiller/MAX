# VEGETA admission procedure — OAC PR10

This procedure is prepared only. It is not executed. No credential is invented. No identity is simulated as proof of real authentication.

It is subordinate to a new independent qualification of this successor.

## Existing authentication path

- Owner session decode: `app._decode_session`, including `SESSIONS.is_revoked`.
- Owner admission: `POST /api/jarvis/minimum/oac011/owner-admission` and revoke.
- Reviewer ingress: existing session or `X-Nexus-Delegation`.
- First-mission completion effect is restricted to the existing task-bound `vegeta` delegation. A session review cannot complete this first mission.

Catalog status stays `PREPARED_NOT_ADMITTED`.

## Minimum owner intervention, after independent qualification

Do this only after VEGETA independently qualifies this successor and the owner explicitly authorizes the grant.

1. Authenticate as the configured owner through the existing session path. Do not paste a password or token into chat.
2. Record the explicit owner admission through `POST /api/jarvis/minimum/oac011/owner-admission`.
3. Queue OAC-011 and let the existing coordinator claim it. This is not catalog admission.
4. Issue a task-bound `vegeta` delegation through the existing owner-session delegation path.
5. Submit and consume for the same attempt. Confirm one live executor fence, one completion and one lineage.
6. Read back F2 as an authenticated scoped reader. Confirm F2 remains diagnostic.
7. Keep OAC-011 unadmitted until that independent review exists and the owner authorizes catalog admission.

No Git write, Knowledge promotion, generated-code execution, holdout, MQL5, premium spend, merge, or automatic admission is part of this grant.
