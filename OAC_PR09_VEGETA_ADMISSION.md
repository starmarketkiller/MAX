# VEGETA admission procedure — OAC PR09

This procedure is prepared only. It is not executed. No credential is invented. No identity is simulated as proof of real authentication.

It is subordinate to a new independent qualification of this successor.

## Endpoint now present

- `POST /api/jarvis/minimum/oac011/owner-admission`
- `POST /api/jarvis/minimum/oac011/owner-admission/revoke`
- `POST /api/jarvis/minimum/independent-review`
- `POST /api/jarvis/minimum/independent-review/consume`
- `GET /api/jarvis/minimum/independent-review/f2`

Owner admission is an explicit grant with stable identity, expiry and revocation. Claim binding is separate. Donor I/O requires a live claim. Catalog status stays `PREPARED_NOT_ADMITTED`.

The server derives donor OID, candidate Git OID, mission, task, tenant, attempt, live claim, contract, artifact and report. Reviewer admission reuses existing session or task-bound delegation. Consume continues through the existing coordinator. Terminal success requires an authentic completion receipt. F2 remains diagnostic.

## Minimum owner intervention, after independent qualification

Do this only after VEGETA independently qualifies this successor and the owner explicitly authorizes the grant.

1. Authenticate as the configured owner through the existing session path. Do not paste a password or token into chat.
2. Record the explicit owner admission through `POST /api/jarvis/minimum/oac011/owner-admission`.
3. Queue OAC-011 and let the existing coordinator claim it. This is not catalog admission.
4. Admit a distinct reviewer by an existing session allowlist or a task-bound `vegeta` delegation.
5. Submit and consume for the same attempt. Confirm the coordinator completes the read-only attempt with an authentic receipt.
6. Read back F2 as an authenticated scoped reader. Confirm F2 remains diagnostic.
7. Keep OAC-011 unadmitted until that independent review exists and the owner authorizes catalog admission.

No Git write, Knowledge promotion, generated-code execution, holdout, MQL5, premium spend, merge, or automatic admission is part of this grant.
