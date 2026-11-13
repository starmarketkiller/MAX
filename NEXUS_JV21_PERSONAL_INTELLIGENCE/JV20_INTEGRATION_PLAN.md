# Integrazione con JV-19 e JV-20

Non si crea un orchestratore. Il dispatcher esistente, quando sarà autorizzato, legge il sidecar. Il contesto personale è un elenco di id, vuoto per le task sintetiche e di repository.

Aggiornamento della memoria di progetto, dopo una corsa:

| Dato | Entra in memoria |
|---|---|
| Risultato del worker | No |
| Risultato del verifier | Sì, come episodio `OBSERVED`, se il test è nel pacchetto |
| Risultato del reviewer | Sì, con `security_independent` copiato dal pacchetto. Nel JV-20 è `false` |
| Decisione dell’utente | Sì, solo se l’evento di approvazione c’è. Nel JV-20 `user_decision` è `null`, quindi non entra |
| Informazione memorizzata | Solo le righe precedenti. `stored_memory` del JV-20 è `null` e resta il default |

Il relay verso ChatGPT resta `CHAT_RELAY_UNAVAILABLE`. Il file redatto del JV-20 è il canale provvisorio. Non contiene il profilo, perché il profilo non esiste ancora.

Il timeout e il restart restano quelli del JV-20: `BLOCKED`, nessun `FAILED` automatico, nessun retry.
