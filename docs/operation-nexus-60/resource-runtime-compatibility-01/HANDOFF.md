# Resource and runtime compatibility 01

Base Claude `803e82fd8cba5ec7e0d19c9e2a52d8946413a49f`. ChatGPT `5f996d135971f525051d73ba018eb317dbc51db8` is that commit plus the desktop manifest. This branch is `cursor/resource-runtime-compat-a146`. No push, no deploy, no model call.

`ollama_worker.py`, `resource_lease.py`, `autoprog_boundary.py`, `implement_cognitive.py`, `capability_graph.py` and `ledger.py` are unchanged. The lease stays Claude's `model_use`.

## Census of `call_local_model`

| Caller | Role | `RESOURCE_MODEL_IN_USE` |
| --- | --- | --- |
| `orchestrator.py` `_run_local` | Production dispatch | Already a wait: `is_admission_denial` → `_defer_for_resource`. No `TASK_FAILED`, no escalation |
| `service.py` direct chat | Production | Was `MISTRAL_DIRECT_FAILED` / `UNAVAILABLE`. Now `WAITING`, no failure event |
| `service.py` query summary | Production | Was a deterministic `RESULT_DELIVERED`. Now `WAITING`, no `RESULT_DELIVERED` |
| `nexus_local_inference_gateway.py` `chat`, `complete`, `interpret` | Production | Was 502 `MODEL_CALL_FAILED` on this code. Now 503 `admission=WAIT` |
| `nexus_agent_bridge.py` + `local_agent_bridge.report_failure` | Production | Was `LOCAL_MODEL_UNAVAILABLE` and `TASK_FAILED`. Now the denial is requeued with `TASK_BLOCKED` and does not consume the attempt cap |
| `cache_pilot/local_batch_acceleration.py` | Pilot batch | Was `LOCAL_FAILED` and a stop. Now `DEFERRED` for the busy job and the jobs after it, one call only |
| `free_coding_worker_v1/tiers.py` `try_local` | Local coding tier | Still `success: false` and no file write. Adds `admission: WAIT` so a caller can retry instead of escalating |
| `engineering_specialist.py` | Specialist review | Was `EXECUTOR_UNAVAILABLE`. Now `SPECIALIST stop RESOURCE_WAIT` |
| `cognitive_window.py`, `openjarvis_model_screen.py` | Measurement harnesses | They record the error. They do not dispatch or escalate. Left as they are |
| Gateway warmup | Best-effort print | Not a mission. Left as it is |
| Tests and monkeypatches | Not production | Unchanged |

`AUTHORIZED_RESIDENTS_ENV` is not given a second meaning here. A resident model that did not come through `model_use` stays outside the lease, as RS-02 already states.

## Ledger path

`EventLedger.path` stays a `str`. Lock names remain `path + ".append"` and `path + ".once"`. `test_ledger_path_gate_01.py` passes for `str`, `Path` and a path-like object.

The Cursor delivery test called `.with_name` on that string. It now wraps the string with `Path` and does not change the ledger.

## ChatGPT `5f996d13`

The manifest `contracts/desktop_capabilities_v1.json` names freefall, parachuting and openultron. `_attach_desktop_executors` registers them declared-only: `execution_authorized` false, empty tools, no terminal, no MT5. The negative test uses a temporary root, so the real manifest does not make “no manifest” fail. `test_desktop_contract_wf06.py` and `test_desktop_convergence_manifest.py`: 45 passed on that commit. `capability_graph.py` was not edited by either side in this round.

## Tests on `803e82fd` plus these caller fixes

No Ollama call. `test_model_in_use_wait_rs02.py`, `test_ledger_path_gate_01.py`, `test_nexus60_delivery.py`, `test_cache_pilot_local_batch_acceleration_v2_03.py`, `test_nexus_local_inference_gateway_v1.py`: 54 passed. Earlier on the same tree: `test_runtime_correction_02.py`, `test_one_request.py`, `test_nexus60_continuity.py`, `test_desktop_contract_wf06.py`, `test_resource_stability_wf06.py` passed with the delivery-cursor test still red; that test is green after the `Path(...)` wrap.
