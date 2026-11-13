# Prove JV-20

Runner: `%TEMP%\nexus-jv20-pilot.py`, copiato in `RUNNER.py`. Stato: `%TEMP%\nexus-jv20-handoff`.

La coda è `TaskQueue` con path temporaneo. Il ledger è `EventLedger` con path temporaneo. I manifest passano `TASK_MANIFEST_V1`. Gli eventi usano solo tipi già nell’enum di `NEXUS_EVENT_V1`. Non è stato aggiunto uno stato. Il motivo di sovrapposizione non ha un `event_type` proprio: il runner non ne inventa uno e lascia il secondo task in `QUEUED`.

Eventi della corsa principale, nell’ordine scritto: `TASK_CREATED`, `TASK_QUEUED`, `TASK_CLAIMED`, `TASK_EXECUTION_STARTED`, `VERIFICATION_PASSED`, `REVIEW_REQUESTED`, `REVIEW_COMPLETED`, `TASK_COMPLETED`, più `NOTIFICATION_SENT` sul file locale. L’orfano ha `TASK_ORPHANED` e `TASK_BLOCKED`.

Il file di lavoro parte con `return sum(xs) / len(xs) - 1` e il worker lo sostituisce con la divisione senza `- 1`. Il verifier carica quel file con `importlib` e non usa il testo del worker.

Il report assente è `TASK` della seconda modifica: stato `QUEUED`, `result_packet` nullo. Non è stato marcato `FAILED`.
