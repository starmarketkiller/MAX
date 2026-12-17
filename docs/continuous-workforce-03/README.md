# CW03 — isolated composition preparation

Inputs: CW02 `3a3b27bcb8e7a39c82da026a733001fdc2b51c0d` and TC08
`4386e92458664e121572f773fc7e32e89e89250b`, common TC07 `f9766517`.
CW02's seven-file delta is applied only to this separate TC08-based worktree.
No Git merge, modification of either input or service activation is involved.

`workforce_readiness.py` adds:

* TC08WorkforceAccess: reuses CW02 admission and TC08 `_wait_deadline` for
  **new RESOURCE blocks only**. Task plan wins, then parent plan. Missing or
  malformed deadlines preserve TC08's unbounded behavior. REVIEW and other
  waits are not given a new policy. Existing blocks are not migrated.
* resource_wait_preflight: read-only local diagnostic of already blocked
  RESOURCE records whose stored until differs from the existing valid
  canonical deadline. Reconciliation requires an authorized operation before
  future dispatcher activation. A clean report is not an admission grant.
* next_mission_observation: stable scheduling digest and priority-based next
  eligible task observation from CW02's scoped canonical queue view. No new
  queue, claim, execution, retry, scheduler, branch or handoff authority.
* build_reader_app: ASGI factory, **never started or mounted**. One route:
  POST `/api/workforce/v1/reader`. Only context/source operations are accepted.

POST is necessary: the existing Bridge-v2 Admission rejects GET. The adapter
reuses LocalAgentBridgeV1.verify_request, GuardedAdmission, VaultAdmission,
ProtectedAnchor and ServiceDelegation; it does not copy their crypto or
fallback to a shared secret. Signer `agent` must match delegation service
`bridge-<agent>`. Reader grants may contain only workforce:read and explicit
workforce:source:<published-id> kinds, with no alternative filesystem grants.
Writer/admin-shaped credentials are refused rather than silently reused.

The host must supply an explicit agent allowlist, qualified admission/STOP
and recovery authority, TLS configuration and a trusted verifier of external
GitHub credential controls. All activation gates default closed. The
github_readonly callback is an integration point, not proof of actual GitHub
permissions; a True value supplied by a fixture is not external authority.
No credentials are inventoried, issued or changed in a real account here.

`signed_read_headers` prepares a request offline using the original
bridge_admission.payload. It obtains no key or token and sends nothing. Never
log its return value. The preexisting CW02 GET probe and legacy BridgeClient
V1 signatures do not directly interoperate with this v2 POST reader.

Example body: `{"op":"context"}` or
`{"op":"source","source_id":"master","offset":0,"limit":1000}`.
Authorization bearer and existing X-Nexus-Bridge-* headers are required.
No queries, docs, alternate original mutation routes or operations exist in
this factory. Reads consume durable anti-replay markers and anchor audit;
"read-only" means no mission/source mutation, not zero security-state writes.

ASGI scheme=https tests do not attest a TLS certificate or network boundary.
The test FakeBackend is not encryption suitable for production. Protected
anchor plus witness restored together remain a recovery trust problem.
Per-request rate limiting inherited from Bridge is process-local; there is
no new durable distributed quota or bounded inventory qualification.

Light verification only (new output directory, no model/service/subprocess):

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
python -I -B -m pytest server/tests/test_workforce_readiness_cw03.py server/tests/test_wait_lifecycle_tc08.py -q -p no:cacheprovider --basetemp '<new-temp>' --junitxml '<new-output.xml>'
```

Do not run broad suites, mutation campaigns, F2, DPAPI, actual TLS/cloud,
workers or benchmarks under this mission. Do not clear the observed stale
heavy-work lock. Those require separate coordination/authorization.

Rollback: discard this isolated delta. If later activated, close reader
admission, retire its specific credentials through the original lifecycle,
preserve checkpoint/replay/audit writes and reconcile existing waits; never
restore an old authority or queue as a shortcut. No migration is run here.
