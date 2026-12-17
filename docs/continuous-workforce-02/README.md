# Continuous Workforce 02 — candidate, not activated

Base: TC07 `f9766517fa057893cc00a752e254e63815592bd1`. No change to app.py,
LocalAgentBridgeV1, dispatcher, claim issuance, credential issuance or models.

`jarvis_v1.workforce_access.WorkforceAccess` composes the existing TaskQueue,
EventLedger, DelegationStore and NonBlockingPolicy. `build_router(access)`
returns an opt-in FastAPI router; nothing mounts it automatically. No startup
command is provided that opens an unauthenticated listener. Tests exercise
the actual router in-process with synthetic identities, temporary canonical
stores and no production credentials.

## Surface

| Route | Delegated kind | Effect |
|---|---|---|
| GET /api/workforce/v1/context | workforce:read | Owner/tenant-filtered task snapshot, priorities/dependencies, claim status without tokens, block fingerprint, latest checkpoint and result digest; catalog of individually delegated publications |
| GET /api/workforce/v1/sources/{source_id} | workforce:source:{source_id} | Exact approved file only, SHA-256 checked, character-based pagination, max 8000 characters/page and 1 MB/publication |
| PUT /api/workforce/v1/tasks/{id}/checkpoint | workforce:checkpoint | Also requires a current task-bound delegation, exact claim/attempt, reference grants, sequence/predecessor CAS and idempotence; writes only canonical task annotations and ledger |
| POST /api/workforce/v1/tasks/{id}/block | workforce:block | Also requires current task binding; calls the existing NonBlockingPolicy; cannot resume or claim |

No endpoint creates missions, credentials, branches, shell commands, pushes,
merges, deployments, approvals or trading actions. Supplying those fields in
a checkpoint is rejected. This restriction does not revoke a cloud product's
separate GitHub credentials. A pre-push hook is not an enforcement boundary.

## Host contract and trust

Default `admission_ready` always returns false. Real activation requires a
qualified external host admission and recovery boundary; an application
boolean or a second file on the same restorable disk is not such evidence.
DelegationStore is trusted state and still vulnerable to simultaneous
rollback of its authority and revocation records. Do not mount this router
for remote agents until that separate gate and the transport are qualified.

The host supplies reviewed/sanitized PublishedSource objects with exact IDs,
absolute paths, hashes and tenant. A matching hash proves bytes, not privacy
or scientific validation. No auto-export of Vault, private notes, holdouts,
raw results or secrets is permitted. An updated source invalidates the old
binding with 409 until a reviewed publication is rebound. References to
results/handoffs are exposed only as approved publications; the context
never dumps an arbitrary result_packet or task prompt.

Writes serialize on the existing delegation lock, then queue transaction,
then ledger locks. Revocation uses the same delegation lock. The queue's
checkpoint history is the retry outbox: a failed append returns unavailable;
an identical authorized retry repairs the existing ledger event once. There
is no global cross-store transaction, automatic boot repair, power-loss
guarantee or recovery-authority qualification. History is capped at 64
checkpoints/task without silently pruning old entries. The content digest
covers the client checkpoint payload; server attribution is trusted queue
metadata, not a cryptographic signature.

Handoff uses existing server-controlled release/reclaim plus a new
owner-issued task-bound delegation. `next_agent` is advisory and never
transfers authority. A blocked mission remains blocked across repeated reads;
this adapter does not invoke a scheduler/evaluator or fabricate a new need.
The existing NonBlockingPolicy still needs trusted probes outside this
adapter; its truth-valued probe is not independently an epoch of change.

## Verification

From the candidate root, use the existing Python 3.12 environment:

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
python tools/nexus_heavy_run.py --wait 0 -- python -I -m pytest server/tests/test_workforce_access_cw02.py server/tests/test_workforce_http_cw02.py server/tests/test_workforce_probe_cw02.py server/tests/test_round_p_delegation.py server/tests/test_non_blocking_policy_gate_03.py server/tests/test_local_agent_bridge_v1.py -q -p no:cacheprovider --basetemp '<new-isolated-temp>' --junitxml '<new-output.xml>'
```

The tests are producer tests, not independent review or cloud qualification.
`tools/workforce_readonly_probe.py` is a prepared GET-only HTTPS client with
TLS verification, redirects denied, response limits, exact baseline checking
and no credential/content logging. Its transport tests are synthetic. It has
not connected Claude Cloud, Cursor Cloud, ChatGPT or VEGETA to a real endpoint.
Only activate it with an authorized minimum reader credential after the
remote gate. Do not point it at Render or substitute admin credentials.

Rollback: unmount the router if ever mounted, retire the specific delegated
grants, stop only this candidate's host, and revert this isolated delta. Do
not restore an old queue over new checkpoints or restore old delegation
state: preserve post-change writes. This candidate does not change existing
record shapes; the extra workforce_checkpoints annotation is additive.
