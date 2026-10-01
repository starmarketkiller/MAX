# NEXUS TASK #0010 — Free Coding Worker V1

**Baseline:** `1eb7e39` (HEAD==origin/main confermato prima di iniziare, nessun commit nel frattempo introduce un executor equivalente). Costruita SOPRA lo scaffolding già esistente (JARVIS_PROGRAMMING_PLAN_V1, Queue/Ledger/Dispatcher, Provider Connector/Policy, review_pipeline_v1) — nessun planner/intent resolver/provider connector duplicato.

## Il gap reale che questa task chiude

Codex aveva costruito il Jarvis Conversational Programming Core (`JARVIS_PROGRAMMING_PLAN_V1`, `server/jarvis_v1/programming.py`) dichiarando esplicitamente nel proprio result packet: *"Execution still requires an authorized existing handler/provider and verifier"* e suggerendo come prossimo passo *"Add a narrowly scoped programming executor after capability and approval review"*. `service.py` già impostava `action="conversational_programming"` per ogni task con un piano, ma **nessuna azione con quel nome esisteva** in `deterministic_worker.ACTIONS` — il task restava bloccato prima ancora di tentare qualcosa.

## Architettura realizzata

```
Jarvis → JARVIS_PROGRAMMING_PLAN_V1 → Free Coding Worker (TIER0_DETERMINISTIC)
       → DETERMINISTIC → LOCAL → FREE_ONLINE → (fallimento verificato) → TIER4_CODEX
       → approval gate (WAITING_APPROVAL, mai auto-merge)
```

**Scelta architetturale centrale**: `conversational_programming` è registrata come azione **deterministica** (non un `LocalTaskHandler`), così il Router (`route()`, §1 della routing policy) la instrada SEMPRE a TIER0 bypassando il capability match su `required_capabilities` — è il worker stesso, internamente, a decidere quale tier tentare, non il Router. Questo riusa gratuitamente tutta la logica già esistente del Core: RESULT_PACKET_V1, l'approval boundary (`touches_real_repo and approval != "AUTO"` → `WAITING_APPROVAL`, mai una scrittura reale), e — con una piccola estensione — l'escalation a TIER4_CODEX.

**Bug reale corretto per rendere possibile l'escalation**: `_run_deterministic()` classificava SEMPRE un fallimento con `classify_failure(result["errors"])` senza segnali strutturati — per un'azione con `code_risk=HIGH` questo cade in `LOCAL_MODEL_CAPABILITY`, che tenta `TIER2_LOCAL_STRONG_RETRY` → `_run_local()` → nessun `LocalTaskHandler` registrato per `conversational_programming` → dead-end a `MANUAL_REVIEW`, mai a Codex. Corretto passando `requires_multi_file_refactor=(record["manifest"].get("code_risk") == "HIGH")` — classificazione `COMPLEX_CODE_CHANGE` → `TIER4_CODEX`, verificato con un test end-to-end reale (nessun handler locale coinvolto, nessun dead-end).

## I 3 tier non-premium

- **DETERMINISTIC**: deliberatamente narrow (un solo pattern dichiarato: creare un `__init__.py` vuoto) — niente fake precision, un "risolutore di codice generico" non esiste e non viene simulato.
- **LOCAL**: Ministral (`ollama_worker.call_local_model`, JSON mode) genera il contenuto completo dei file nell'allowlist, mai una diff (più affidabile da un modello 3B). 1 retry con il feedback del test fallito (stessa costante `RETRY_MAX_ATTEMPTS=1` del Core). **Provato con una vera chiamata a Ollama**: bug a una riga (`'Hello ' + name` → manca `'!'`) corretto correttamente e verificato dal test reale.
- **FREE_ONLINE**: nessuna chiamata di rete — coerente con `NEXUS_GROQ_LIVE_EVALUATION_ADAPTER_V1` (Groq è "evaluation-only", non promuovibile a produzione senza revisione separata). Il tier esiste nel codice ma dichiara sempre `attempted=False`.

## Sicurezza (P0)

- **Workspace isolata**: copia temporanea e scartabile, SOLO i file dell'allowlist, mai il repository reale — verificato: dopo un successo del worker, il file reale rimane invariato, la patch corretta esiste solo come proposta JSON in `runtime_state/proposals/<task_id>.json`.
- **Allowlist filesystem**: fail-closed su attraversamento directory, path assoluti, pattern `secret`/`.env`.
- **Patch bounded**: max 3 file, max 120 righe di delta totale — violazioni rifiutate, mai troncate silenziosamente.
- **Test command allowlist**: SOLO `pytest`/`python -m pytest` come argv esplicito (mai `shell=True`), verificato che un comando arbitrario (`bash -c "..."`) viene rifiutato e non eseguito.
- **Nessun git push/deploy/accesso a secrets** in tutto il modulo — nessuna di queste operazioni è nemmeno importata.
- **Nessun auto-merge**: ogni successo finisce in `WAITING_APPROVAL`, mai scritto al repository reale.

## Metriche

`PREMIUM_CALLS_AVOIDED`, `FREE_WORKER_TASKS_COMPLETED`, `LOCAL_WORKER_TASKS_COMPLETED` — append-only JSONL (stessa disciplina del ledger/learning_telemetry), verificate con test dedicati.

## Limitazioni dichiarate

- DETERMINISTIC riconosce un solo pattern per design (onestà > copertura finta).
- La workspace isolata copia solo l'allowlist: una patch che richiede moduli importati ma non dichiarati falliràper `ModuleNotFoundError` anche se la logica è corretta — limite intrinseco dell'isolamento, non un bug.
- Il merge della patch APPROVATA nel repository reale non è implementato — questa task si ferma deliberatamente all'approval gate, come richiesto dall'architettura target.

## Deliverable

`server/free_coding_worker_v1/` (workspace.py, patch_bounds.py, command_allowlist.py, metrics.py, tiers.py, worker.py), estensioni additive a `core/deterministic_worker.py` (+azione) e `core/orchestrator.py` (+1 riga di classificazione), `server/jarvis_v1/service.py` (+task_id in action_params), `server/tests/test_free_coding_worker_v1.py` (23 test), `verify_nexus_task_0010.py`, `build_free_coding_worker_v1_result_packet.py`.

## Regressione

`verify_nexus_task_0010.py`: **PASSED** (DETERMINISTIC end-to-end reale, repo reale mai scritto, comando fuori allowlist rifiutato, routing TIER0 confermato, escalation a TIER4_CODEX confermata, mai MANUAL_REVIEW). `test_free_coding_worker_v1.py`: 23/23. Suite completa `server/orchestrator_v1/`+`server/tests/`: **543/543** (prima di questa task: 520).

## Decisione finale

**`FREE_CODING_WORKER_V1_READY_WITH_LIMITATIONS`**. Confidence HIGH. Zero chiamate premium per costruire questa task (integrazione su scaffolding già esistente di Codex). Nessun push, nessun deploy — solo commit locale, come richiesto esplicitamente.

## Prossimo passo

Jarvis può ora, in teoria, eseguire task di coding reali senza Codex come default — resta da osservare il comportamento end-to-end nel dispatcher di produzione (questa task l'ha verificato tramite `Orchestrator.process_task()` diretto, non tramite il `DurableQueueDispatcher` in esecuzione nel processo `app.py` reale). Suggerito un passo successivo separato per il merge di una patch approvata (git apply controllato, mai automatico) — oggi il flusso si ferma correttamente a `WAITING_APPROVAL`.
