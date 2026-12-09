# JV-36 — Coda concorrente, candidato isolato

Il sorgente `server/orchestrator_v1/core/task_queue.py` non è stato modificato. Contiene ancora il vincolo single-process e `threading.RLock`, e non contiene `ProcessLock`. Il dispatcher di produzione non è stato avviato.

Il candidato è `server/jarvis_v1/dispatch/concurrent_claim.py`. Usa la TaskQueue già presente, il `ProcessLock` sul file di fixture e un sidecar `leases.json` per idempotenza, lease e heartbeat. I permessi restano `synthetic_noop`: una capability in più torna `capability_change_denied` e il ledger riceve `APPROVAL_DENIED`.

## Contratto provato

Due processi hanno chiamato `claim` sulla stessa fixture. Uno solo ha ricevuto il token. L'altro è tornato con `claimed: false`.

Una seconda `create` con la stessa chiave ha restituito lo stesso `task_id` e `created: false`.

Un processo ha preso la task con lease di 1 secondo ed è stato terminato durante l'attesa. Dopo la scadenza, `reconcile` ha portato lo stato a `BLOCKED` con `LEASE_EXPIRED`. Lo stato non è `COMPLETED`.

`reject` porta una task `RUNNING` a `ESCALATION_REQUIRED`. Il `report` successivo torna `review_rejected` e `promoted: false`. Lo stato resta `ESCALATION_REQUIRED`. Il rapporto completato, quando la review non è respinta, scrive nel ledger `TASK_COMPLETED` con il digest SHA-256 del payload canonico, non con un riepilogo libero al posto della prova.

## Fuori da questo candidato

Il lock di produzione resta dentro il processo. Due worker sulla `queue.json` reale, senza questo sidecar e senza il file lock, non sono coperti da queste prove. Spostare il candidato nella coda usata dal dispatcher richiede un gate dedicato.
