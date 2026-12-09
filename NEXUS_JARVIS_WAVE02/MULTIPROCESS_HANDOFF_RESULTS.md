# Handoff multiprocesso

**Verdetto:** PASS sulle fixture temporanee. BLOCKED per il dispatcher di produzione.
**Processi:** solo `python.exe` di test, avviati e conclusi da pytest. Nessun Aider, nessun dispatcher residente, nessun dato del Vault.

`TaskQueue` dichiara nel proprio file di essere single-process e protegge lo stato con `threading.RLock`. Due processi che chiamano `claim_next` senza un lock esterno possono sovrascrivere il JSON. Quel file non è stato modificato.

L’adattatore di prova aggiunge `ProcessLock` su un file accanto alla fixture. I worker sono `wave02_worker.py`. Il modulo non importa `DurableQueueDispatcher`.

## Esiti

Pytest: 5 passed in 2,78 s, più i 4 test di dispatch già esistenti.

| Caso | Esito |
|---|---|
| Chat simulata che chiede `read_vault` | PASS, richiesta rifiutata, coda vuota |
| Approvazione non esplicita | PASS, resta `WAITING_APPROVAL` |
| Approvazione esplicita | PASS, `QUEUED`, capability invariata |
| Due processi in claim insieme | PASS, uno solo ottiene la task |
| Timeout del worker fittizio | PASS, stato `FAILED`, errore `TIMEOUT` |
| Review respinta da un altro ruolo | PASS, `ESCALATION_REQUIRED` |
| Due processi, stesso correlation id | PASS, un report registrato e un duplicato |
| Worker ucciso in `RUNNING` e riavvio | PASS, `BLOCKED` con `ORPHANED_RUNNING_AFTER_RESTART` |
| Dispatcher di produzione | Non avviato |
| `TaskQueue` fra processi senza il lock nuovo | BLOCKED, il lock interno non attraversa i processi |

I permessi della task restano `synthetic_noop`. L’approvazione non li allarga.

## Patch

`server/jarvis_v1/dispatch/file_lock.py` e `wave02_worker.py`. Sono codice di prova nel branch Wave 02. Non sono caricati dal gateway sulla porta 8765.

## Prossime tre azioni

1. Lasciare spento il dispatcher di produzione.
2. Non lanciare due worker veri sulla coda JSON attuale.
3. Prima di un worker reale, decidere se il lock di file entra nell’adattatore definitivo o se la coda diventa un solo processo che parla con i worker via un canale.
