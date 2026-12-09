# JV-27 — collegamento Jarvis e dispatcher

**Stato:** PARTIAL.
**Commit di base:** `dbb5373`. Il dispatcher di produzione non è stato avviato.

## Riuso

L'adattatore usa `TaskQueue` e `EventLedger` già presenti. Non definisce una seconda coda e non chiama `DurableQueueDispatcher.start`. Gli stati sono solo quelli di `ALLOWED_TRANSITIONS`.

Il flusso sintetico è: Desktop → richiesta in coda → attesa di approvazione → claim → worker fittizio → ledger → report nel `result_packet`.

La chat passa da `permissions.decide`. Può preparare una task sintetica solo con autorizzazione esplicita. La capability resta `synthetic_noop`. Una richiesta che aggiunge `read_vault` non crea nemmeno il record.

## Comportamenti provati

| Caso | Esito nel temporaneo |
|---|---|
| Creazione | `WAITING_APPROVAL` |
| Approvazione senza sì esplicito | Resta in attesa |
| Approvazione esplicita | `QUEUED`, capability invariata |
| Claim | Un solo worker riceve il token |
| Esecuzione simulata | `COMPLETED` e summary nel report |
| Report mancante | `BLOCKED`, non completata |
| Timeout | `FAILED` con `TIMEOUT` |
| Cancellazione prima del claim | `CANCELLED` |
| Cancellazione durante `RUNNING` | `BLOCKED`, perché la macchina a stati non permette `RUNNING` → `CANCELLED` |
| Stop d'emergenza | Blocca le richieste aperte e rifiuta le nuove |
| Riavvio su task `RUNNING` | `BLOCKED` con `ORPHANED_RUNNING_AFTER_RESTART` |

## Test

Eseguiti: 4 test in `test_jv27_desktop_dispatch.py`.

Solo proposti: collegare l'adattatore alla finestra, avviare il dispatcher vero, usare un worker che non sia una funzione in-processo.

## Rischi e autorizzazioni

Manca il sì per avviare il dispatcher e per il primo worker reale. L'adattatore non concede permessi nuovi. Il report sintetico non è un risultato attestato del repository MAX.

## Prossime tre azioni

1. Tenere il dispatcher spento finché JV-26 non ha un account limitato.
2. Far passare una task sintetica dalla finestra solo con un sì dedicato.
3. Mostrare lo stato letto dal ledger, non una frase del modello.
