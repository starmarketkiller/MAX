# JV-28 — protocollo fra agenti

**Stato:** PARTIAL.
**Commit di base:** `dbb5373`. Il protocollo usa le task di JV-27 e non introduce un formato parallelo.

## Messaggio

Versione 1. Campi obbligatori: `task_id`, `execution_id`, `sender_id`, `recipient`, `permissions`, `baseline`, `artifact_digest`, `state`, `correlation_id`. Il digest è SHA-256 del JSON canonico dell'artefatto.

L'identità accettata è quella del registro `verified_senders` passato dal chiamante. Un campo `verified: true` dentro il messaggio viene rifiutato. I permessi devono essere un sottoinsieme di `required_capabilities` della task. `workers_do_not_approve` restituisce sempre false.

## Prove sintetiche

| Caso | Esito |
|---|---|
| Messaggio duplicato | Il secondo non cambia lo stato |
| Messaggio tardivo | `late_message` su una task già terminale |
| Connessione persa | Nessuna applicazione, lo stato resta `RUNNING` |
| Review respinta | `ESCALATION_REQUIRED`, non un'approvazione |
| Report mancante | `BLOCKED` |
| Riavvio dopo task incerta | `BLOCKED`, il report successivo è tardivo |
| Due worker | Il secondo `execution_id` riceve `execution_conflict` |
| Escalation di privilegi | `privilege_escalation`, lo stato non cambia |

Due worker distinti che hanno elaborato la stessa task non producono un'approvazione. Il test lo fissa.

## Test

Eseguiti: 2 test in `test_jv28_agent_protocol.py`, insieme ai 4 di JV-27.

Solo proposti: due processi separati, un revisore che non vede la patch prima della review, un canale di rete.

## Rischi e autorizzazioni

Manca l'autorizzazione per agenti reali. Il mittente di queste prove è una stringa nel registro di test, non un account Windows. F08 resta non iniziata: il revisore sintetico condivide il processo.

## Prossime tre azioni

1. Non trattare questo PASS sintetico come indipendenza fra agenti.
2. Collegare il protocollo all'account di JV-26 prima di un worker vero.
3. Tenere la versione 1. Un messaggio di un'altra versione viene rifiutato.
