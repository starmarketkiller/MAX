# Minimum owner procedure — OAC PR11

Prepared only. Not executed. No credential is invented.

## Missing prerequisites

1. Independent qualification of this successor.
2. Explicit owner authorization for the OAC-011 grant.
3. A real owner session through the existing `_decode_session` path.
4. A distinct real VEGETA reviewer through the existing task-bound delegation. Fixture principals are not that identity.
5. Release 07 remains inactive. Port 8000 is occupied by the current Release 05 process. Cutover requires a later explicit maintenance authorization.

## Procedure, only after those prerequisites

1. Authenticate as the configured owner. Do not paste a password or token into chat.
2. `POST /api/jarvis/minimum/oac011/owner-admission`.
3. Queue OAC-011 and let the existing coordinator claim it.
4. Issue a task-bound `vegeta` delegation.
5. Submit and consume the same attempt.
6. Read `GET /api/jarvis/minimum/independent-review/f2` and `GET /api/jarvis/minimum/oac011/result`. Confirm the historical receipt is not a new permission.
7. Keep catalog status `PREPARED_NOT_ADMITTED` until the owner separately authorizes catalog admission.

No merge, deploy, Release 07 cutover, Git write, trading, sealed data or premium spend.
