# Cursor runtime correction 02 — handoff

Baseline `d7dc00a2649f148298bf273cd5a5b108a17f392a` on `cursor/openjarvis-qualification-01-a146`.
Sources read, not merged: Desktop Accelerator 01 `4758919bbbc328d80c6b64081db146c40080c52e`, Desktop Accelerator 02 `2bb0dd5a5f5ed554c2bdfae11539eccdcc697148`, VEGETA review `VEGETA_DESKTOP_ACCELERATOR_01_INDEPENDENT_REVIEW_4758919.md`, Direct Development delta `VEGETA_ROUND_Q_DIRECT_DEVELOPMENT_DELTA_REVIEW_01.md`.
AO05–AO08 stay on this branch. The unfinished AO09 edit of `desktop_surface.py` is in git stash `AO09 partial desktop surface, kept out of COR-02`. It was not committed.
F03, F10 and Q05 were not edited. No push, deploy, production credential, or live trade.

## COR-24 — reconciler on the real startup and resume cycle

The accelerator method `reconcile_proposal_events` is a call. VEGETA section C says ordinary `EventLedger.append` is not under the same exclusive writer as `append_once`, and this ledger has no `append_once` and only a process-local `RLock`.

`observe()` now runs from `JarvisService` construction, `DurableQueueDispatcher.start`, and `Orchestrator.resume_orphaned_task`. It records the phase and returns. It does not append and it does not repair. A ledger that merely grows `append_once` plus `cross_process_writer` still gets `ACTIVATION_WITHHELD`.

- Raccordo al ciclo: 100%
- Attivazione della riparazione: 0%
- Fase complessiva: 50%

## COR-29 — operational F2 link

`classify_link` is attached to every `OperationalCycle.run` result that already carries `f2_closed`, and to `OneRequest.run`.

| Kind | What it is |
| --- | --- |
| PREPARATION | The local reader seal, including `ACCEPTED` and the word `native` |
| SYNTHETIC_FIXTURE | An injected fixture |
| REAL_TRANSPORT | Not produced. `real_transport` stays false and `f2_closed` stays false |

Power-loss, cross-boot and NTFS deadline-commit F2 stay open.

- Qualificazione del collegamento: 100%
- Trasporto F2 reale: 0%
- Fase complessiva: 50%

## COR-13 — native transport toward VEGETA

`vegeta_transport` builds the existing manual packet. `sent` is false. `invocation` is `manual-handoff`. `fixture=True` is `SYNTHETIC_FIXTURE`. Nothing is opened toward VEGETA.

- Verifica del trasporto: 100%
- Trasporto nativo reale: 0%
- Fase complessiva: 50%

## COR-18 — Research Memory on the original `one_request.py`

`OneRequest.run` calls `bind_research_memory` on the same path that already loads knowledge. The canonical `research_memory_v1.jsonl` is only checked for presence and is not appended. An isolated `ResearchMemory` passed by the caller receives one `OBSERVATION`. The same mission id does not append a second record.

- Collegamento al percorso originale: 100%
- Scrittura sul file canonico: 0%
- Fase complessiva: 80% (the original path is connected; the canonical store stays read-only)

## Tests

`server/tests/test_runtime_correction_02.py`: 4 passed.
Regression: `test_one_request.py`, `test_external_route.py`, `test_jarvis_operational_completion.py`, `test_durable_queue_dispatcher_v1.py`: 29 passed.
Extra cost: 0 euro.
