# JV-40 — Catena sintetica

Componenti riusati: `DesktopDispatchAdapter` (JV-27), `AgentProtocol` (JV-28), `ConcurrentClaims` e `wave03_worker` (JV-36), più la classe `DurableQueueDispatcher` puntata su una coda temporanea. Non è stato aggiunto un orchestratore nuovo. `server/orchestrator_v1/core/task_queue.py` non è stato modificato. Il dispatcher di produzione non è stato avviato. Nessun agente reale è stato acceso.

## Eseguiti

`python -m pytest server/tests/test_jv_wave04.py server/tests/test_jv23_desktop_v1.py --basetemp C:\Users\User\ClaudeWork\jv23-pytest\wave04d`

19 passed. I sette test di Wave 04 coprono la route desktop, il rifiuto della porta 8765 senza flag, la decisione di rollback, e la catena sotto.

| Requisito | Esito sulla coda temporanea |
|---|---|
| Claim fra processi | Due processi, un solo `claimed: true` |
| Permessi immutabili | Una capability in più torna `capability_change_denied`. Il manifest accettato resta `synthetic_noop` |
| Identità del worker | `executor` e digest portano `synthetic-worker-a`. Il reviewer è `reviewer-1` |
| Review indipendente | `review_rejected` lascia `ESCALATION_REQUIRED`. `approved` è falso |
| Idempotenza del messaggio | La seconda consegna dello stesso correlation id torna `duplicate` |
| Review respinta | Lo stato non diventa `COMPLETED` |
| Arresto inatteso | Un `RUNNING` lasciato indietro, riletto da `DurableQueueDispatcher.start` con predicato che non prende lavoro nuovo, diventa `BLOCKED` |
| Report verificabile | Il percorso `report` chiude in `COMPLETED` e il digest SHA-256 è nel ledger |
| Stop di emergenza | Una task in `WAITING_APPROVAL` diventa `CANCELLED` |

Il percorso della coda di test contiene `queue.json` sotto la directory temporanea e non contiene `runtime_state`.

## Non eseguiti

Il dispatcher collegato alla coda di produzione. Un worker Aider. Una task su MAX. Un provider esterno. Il recupero è stato provato sulla classe e su una coda temporanea, non sul processo che oggi non è in esecuzione come dispatcher di produzione.
