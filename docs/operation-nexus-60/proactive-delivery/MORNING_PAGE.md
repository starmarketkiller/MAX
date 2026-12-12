# NEXUS 60 — Morning Page, consegna proattiva

Tentativo: JARVIS-DELIVERY-01. Misura: 2026-12-10 23:27:28 Europe/Rome. OID di partenza: `23455944b667df2da0ded8cc1be531de869fd4c5`.
Il risultato 323 non è stato ricalcolato. Telegram non è stato chiamato. Nessun servizio è rimasto avviato.

## Stati, con i nomi già presenti nel sistema

- NOTIFICATION_CANDIDATE: record di coda `COMPLETED` con `verifier.passed` vero e evento `TASK_COMPLETED` già sul ledger. Non è un nuovo tipo di evento.
- NOTIFICATION_GENERATED: la risposta è costruita in memoria da `build_task_result`. Non è durevole.
- NOTIFICATION_PERSISTED: evento esistente `NOTIFICATION_SENT`, canale `LEDGER`, priorità `INFO`.
- NOTIFICATION_DELIVERED: `last_result` nella conversazione di origine, poi evento esistente `RESULT_DELIVERED`.
- DELIVERY_ACKNOWLEDGED: non esiste un evento che significhi che l'Owner ha letto il messaggio. `owner_acknowledged` resta false.

## Consegna della missione unica

- Il workspace di questa prova contiene solo `TASK_6BF8ED62F0AC`, copiato dal risultato già verificato.
- «Risposta verificata: answer=323» è in `jarvis-local` per l'identità `owner`, senza una domanda «Hai finito?».
- Dopo una nuova istanza il testo resta «Risposta verificata: answer=323».
- Replay: `NOTIFICATION_SENT` 1 prima e 1 dopo; `RESULT_DELIVERED` 1 prima e 1 dopo.
- Questo replay è a processo singolo. Il ledger non ha un vincolo di unicità: non è una garanzia exactly-once.

## Controlli negativi

- La conversazione reale con tre missioni verificate non scrive un risultato unico. La lettura è AMBIGUOUS.
- Un'identità diversa riceve IDENTITY.
- Missione non completata, missione non verificata, payload in conflitto e le tre interruzioni (prima della persistenza, prima della consegna in conversazione, prima di `RESULT_DELIVERED`) sono nei test deterministici. La ripresa non duplica `NOTIFICATION_SENT`.

## F-RL-19, F-RL-20, F-RL-21

- F-RL-19 resta remaining_after_stop=[], resumed_steps=0.
- La discesa di Aider a 3.965 GiB resta registrata. Le soglie non sono state abbassate.
- F-RL-21 resta aperto: il watcher persiste l'offset prima della ricevuta a valle. Qui non viene dichiarato exactly-once.

## Disponibilità permanente

- Il dispatcher non è in esecuzione. La consegna è una passata richiamata, non un servizio.

## Prossimo collegamento

- Una ricevuta dell'Owner, distinta da `RESULT_DELIVERED`, quando esisterà un canale letto davvero. Non è questo tentativo.
