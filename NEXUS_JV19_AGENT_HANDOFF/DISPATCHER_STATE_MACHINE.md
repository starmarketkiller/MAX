# Macchina degli stati

Gli stati canonici restano quelli di `TaskQueue.STATES`. La vista JV-19 è una proiezione per l’operatore. Non è una seconda macchina e non rinomina i record.

## Proiezione

| Vista JV-19 | Record canonico | Condizione |
|---|---|---|
| `CREATED` | `CREATED` | Manifest accettato, non ancora in coda |
| `APPROVAL_REQUIRED` | `QUEUED` poi `WAITING_APPROVAL`, oppure `WAITING_APPROVAL` | `approval_required` diverso da `AUTO` e il sì non è registrato. Oggi `CREATED` non transita direttamente a `WAITING_APPROVAL`: il passaggio lecito è `CREATED` → `QUEUED` → `WAITING_APPROVAL` |
| `QUEUED` | `QUEUED` | Prerequisiti veri, nessun claim attivo |
| `ASSIGNED` | `QUEUED` con `dispatch_claim` non scaduto | Il claim esiste già. Lo stato diventa `RUNNING` solo quando l’orchestratore inizia il lavoro |
| `RUNNING` | `RUNNING`, e `WAITING_PROVIDER` se il lavoro è ancora la stessa corsa | Lease valido |
| `REPORT_RECEIVED` | `WAITING_APPROVAL` o `ESCALATION_REQUIRED` con `result_packet` presente | Il pacchetto c’è. Non è ancora un PASS |
| `REVIEW_REQUIRED` | `WAITING_APPROVAL`, `WAITING_REVIEW_PROVIDER` | Manca la review indipendente o l’approvazione |
| `COMPLETED` | `COMPLETED` | Verifier e, se richiesto, approvazione registrati |
| `CHANGES_REQUIRED` | `QUEUED` dopo rework, oppure `ESCALATION_REQUIRED` | Il reviewer ha chiesto modifiche. Il motivo sta nel ledger, non in un stato nuovo |
| `BLOCKED` | `BLOCKED` | Confine, ambiguità o dipendenza impossibile |
| `CANCELLED` | `CANCELLED` | Stop umano. È terminale |
| `TIMED_OUT` | `BLOCKED` con classificazione di lease o di orfano | Solo dopo la riconciliazione descritta sotto |
| `UNKNOWN` | nessuno, oppure disaccordo | Il canale non risponde, o awareness segna `CONTRADICTORY` / `STALE` |

`FAILED` resta nel record quando il verifier ha un esito negativo distinto da un timeout. La vista non lo chiama `TIMED_OUT`. `PROPOSAL_ACCEPTED` e `PROPOSAL_REJECTED` restano terminali del gate `ACCEPT_ONLY` e non diventano `COMPLETED`.

## Timeout

Un timeout non chiude il lavoro come fallito. Il dispatcher, prima di un’altra corsa, legge il claim, il lease e il processo o il run esterno.

1. Se il lease è valido e il canale risponde, la corsa resta `RUNNING`.
2. Se il lease è scaduto e il canale mostra la corsa ancora viva, si rinnova solo il lease dello stesso `run_id`, senza un secondo worker.
3. Se il canale non risponde, lo stato vista è `UNKNOWN` e il record non torna in `QUEUED`.
4. Se la corsa è morta e il diff è ambiguo, si applica il comportamento già presente: `BLOCKED`, classificazione `ORPHANED_RUNNING_AFTER_RESTART` o `DISPATCH_EXECUTION_AMBIGUOUS`, nessun replay.
5. Solo un operatore, dopo aver letto evidenze e file, può riportare un `BLOCKED` o un `FAILED` in `QUEUED`. Quella nuova corsa ha un `run_id` nuovo.

`recover_orphaned_running` fa già il punto 4 al riavvio del processo. JV-19 non aggiunge un retry automatico.

## Duplicati e file condivisi

`submit` e `submit_idempotent` restano l’unico controllo di identità. Una seconda richiesta con la stessa chiave e la stessa impronta restituisce il record esistente. Una chiave riusata con un’altra impronta è un rifiuto.

Prima di scrivere `dispatch_claim`, il dispatcher calcola l’intersezione fra `files_allowed` del candidato e i file di ogni record `QUEUED` con claim attivo o `RUNNING`. Se l’intersezione non è vuota, il candidato resta `QUEUED` con un evento `FILE_OVERLAP` e non parte. `claim_next` oggi non fa questo confronto: è il controllo da aggiungere nel pilota sintetico, sullo stato temporaneo, prima di toccare la coda reale.

Due task che solo leggono lo stesso file possono correre insieme solo se entrambi hanno `file_access` di lettura e nessun permesso di scrittura. Il default è la mutua esclusione.

## Stop

`CANCELLED` si chiede dall’operatore. Il dispatcher revoca il lease e registra l’evento. Non cancella il ledger. Se l’agente non conferma lo stop, la vista diventa `UNKNOWN` e i file restano sotto il divieto del sidecar fino alla riconciliazione.
