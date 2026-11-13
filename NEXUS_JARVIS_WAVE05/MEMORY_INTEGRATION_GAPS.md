# Distanza tra JV-21, JV-22 e la finestra

JV-21 definisce tre memorie: personale, di progetto, episodica. JV-22 le riusa e tiene la memoria di sessione in `ConversationStore`. Nessuna delle due è collegata al processo della finestra desktop.

## Cosa c'è oggi

| Piano | Dove sta | Collegato alla chat |
|---|---|---|
| Conversazione della finestra | `%LOCALAPPDATA%\NEXUS\jarvis-desktop\history.json` | Sì, come cronologia inviata al modello. È temporanea. Non è memoria permanente |
| Profilo confermato | `profile.json`, quattro categorie | No. Resta `UNKNOWN` finché l'utente preme Salva. Il prompt dice di non ricavare il profilo dalla chat |
| Memoria personale JV-21 | Progetto in `NEXUS_JV21_PERSONAL_INTELLIGENCE`. Il file vivo è previsto fuori dal repository pubblico | No. Nessun percorso è letto dalla finestra |
| Memoria di progetto | Stesso progetto, record con fonte osservata | No |
| Memoria episodica | Stesso progetto, verifier e decisione, non la prosa del worker | No |
| Stato operativo | Coda e ledger, entrambi assenti nei due alberi controllati | Solo se l'utente apre il tab Stato. `QUEUE_ABSENT` non entra nel messaggio di chat |

`ConversationStore` del servizio Jarvis non è il file `history.json` della finestra. Sono due cronologie diverse.

## Proposta, non attivata sui dati reali

`jarvis_v1.desktop.memory_proposal` prepara una modifica e non scrive. `confirm(..., confirmed=False)` lascia la categoria `PENDING`. Solo `confirmed=True` passa da `ProfileStore.save_category`, che è già il salvataggio manuale del profilo.

La chat non chiama questa funzione. Nessun dato personale è stato importato. Una memoria JV-21 vera richiede, in un passaggio successivo, il percorso locale scelto dal proprietario e un sì esplicito per ogni categoria. La cronologia non va copiata in quella memoria.
