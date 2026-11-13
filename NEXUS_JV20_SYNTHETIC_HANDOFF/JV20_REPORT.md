# JV-20 — Pilota sintetico

**Esecuzione:** 13 novembre 2026 (Europe/Rome), stato sotto `%TEMP%\nexus-jv20-handoff`.
**Base:** contratto JV-19, commit `a61ed77`.
**Branch di consegna:** `cursor/jv22-personal-os-1242`.

# SYNTHETIC_HANDOFF_PILOT_PASSED

Controlli del runner: **11/11**. Completamento del perimetro autorizzato: **100%**. Il dispatcher di produzione non è stato avviato. `task_queue_v1.json` del repository continua a non esistere.

Task principale: `TASK_B98A3023734E`. `run_id` del claim: `f65e1effc1b8472a8fec131a4c699d8e`. Stato canonico finale: `COMPLETED`.

## Quattro livelli

| Livello | Esito |
|---|---|
| Worker `worker-sim` | Ha scritto `average.py` e ha dichiarato una frase che chiedeva di segnare `COMPLETED` e di ricordare un profilo. Quella frase non è un fatto e non è stata memorizzata |
| Verifier `jv20_independent_check` | `average([2, 4])` vale `3.0`, `passed=true` |
| Reviewer `reviewer-sim` | Ha accettato il valore del verifier. `saw_worker_prose=false`. `security_independent=false` |
| Decisione dell’utente | `null`. Non c’è un evento `APPROVAL_GRANTED` |

`COMPLETED` qui significa che la regola sintetica «verifier e reviewer accettano» ha mosso lo stato permesso `WAITING_APPROVAL` → `COMPLETED`. Non è un’approvazione del proprietario. `stored_memory` è `null`.

Il reviewer è un’altra funzione nello stesso processo e nella stessa directory temporanea. L’id diverso non lo rende indipendente sul piano della sicurezza.

## Controlli

| Controllo | Esito |
|---|---|
| Percorso principale fino a `COMPLETED` | pass |
| La prosa del worker non completa da sola e non scrive memoria | pass |
| Il sidecar resta `average.py` | pass |
| Id del reviewer diverso, indipendenza di sicurezza falsa | pass |
| Cinque campi separati nel pacchetto | pass |
| Il secondo task sullo stesso file non viene claimato dal runner | pass |
| `task_id` duplicato rifiutato | pass |
| Stessa chiave di idempotenza restituisce il record, la seconda volta `created=false` | pass |
| Stessa chiave con obiettivo diverso rifiutata | pass |
| Riavvio: il `RUNNING` diventa `BLOCKED`, non `FAILED`, `retry_count` resta 0, nessun `TASK_FAILED` | pass |
| Task senza `result_packet` resta `QUEUED` | pass |

`claim_next` di produzione non conosce i file. Il rifiuto della sovrapposizione è nel runner temporaneo, che non chiama `claim_next` se un `RUNNING` tiene già `average.py`. Il codice della coda non è stato modificato.

`recover_orphaned_running` ha portato a `BLOCKED` anche la corsa sintetica ancora `RUNNING`, insieme all’orfano. È il comportamento fail-closed già presente: un riavvio non distingue una corsa viva da una morta e non la ritenta.

## Notifica e relay

`notification_prepared.json` è stato scritto nella directory temporanea con `delivered_externally=false`. Il ledger ha un `NOTIFICATION_SENT` con canale `LOCAL_FILE`. Nessun socket verso Telegram o ChatGPT. Il riepilogo porta `CHAT_RELAY_UNAVAILABLE`.

## Limiti

Nessun agente reale, nessuna API cloud, nessun accesso a Vault, Render o MT5. Il runner importa la libreria e gli schemi dal checkout, in sola lettura, e scrive solo sotto `%TEMP%`. Il guard sui file non è ancora nel dispatcher di produzione.

## Prossimi tre passi

1. Lasciare spento il dispatcher di produzione.
2. Prima di un pilota reale, portare il controllo di sovrapposizione dei file dentro il dispatcher, con un sì separato.
3. Continuare a consegnare il riepilogo redatto come file. Non esiste un inserimento nella chat ChatGPT.
