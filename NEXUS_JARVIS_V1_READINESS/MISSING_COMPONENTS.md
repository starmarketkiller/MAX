# Componenti mancanti

Da aggiungere, senza duplicare quelli già in `FEATURE_MATRIX.md`.

| Pezzo | Perché manca | Si appoggia a |
|---|---|---|
| Finestra desktop | Il piano c’è, il processo no | `local_chat_cli`, gateway `127.0.0.1:8765` |
| Collegamento di avvio di Jarvis e recupero della finestra | Parte solo Ollama | `recover_orphaned_running` per i task, non per la UI |
| Voce in e voce out | Zero moduli | Da scegliere in locale e a costo zero, dopo la finestra |
| Domanda di stato dentro la chat | Awareness e chat non sono sullo stesso percorso utente | `awareness/skills.py`, coda se il file esiste |
| Memoria personale | Lo store attuale ha un TTL e campi operativi | Progetto JV-21, file locale fuori dal repo pubblico |
| Scheduler dei promemoria | Commento esplicito in `service.py` | `NotificationEngine`, prima solo ledger |
| Guardia di sovrapposizione file nel dispatcher | `claim_next` non guarda i file. JV-20 la applica solo nel runner temporaneo | `DurableQueueDispatcher` |
| Relay dei rapporti | API ChatGPT di piattaforma diversa dalla chat aperta | File redatto, come JV-19 e JV-20 |
| Collaudo unico dei dieci requisiti | I test sono spezzati e spesso mockati | La lista in `USER_JOURNEY_TESTS.md` |

Non mancano, e non vanno riscritti: coda, ledger, manifest, result packet, ponte locale, policy premium, worker di coding delimitato, gateway di inferenza.
