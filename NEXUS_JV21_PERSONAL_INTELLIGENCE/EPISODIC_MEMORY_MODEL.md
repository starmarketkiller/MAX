# Memoria episodica

Livello 3. Una corsa, una correzione, una notifica preparata. La fonte è il ledger o un file di evidenza con hash.

`source` vale `OBSERVED` per un evento di ledger e `DECLARED` se il proprietario commenta l’episodio. Il commento è un record collegato, non una modifica dell’evento.

`verification` di un episodio osservato è `VERIFIED` solo se l’evento è nel ledger temporaneo o di produzione. Il testo del worker resta `DECLARED` dentro il pacchetto e non viene promosso.

`sensitivity` segue il contenuto: un episodio sintetico JV-20 è `SYNTHETIC`. Un episodio che nominasse un dato personale sarebbe `PERSONAL` e non entrerebbe nel repo pubblico.

`scope` è `RUN`. `review_after` è la chiusura della corsa, salvo un episodio che il proprietario chiede di tenere.

Il JV-20 ha già la forma: `worker_result`, `verifier_result`, `reviewer_result`, `user_decision`, `stored_memory`. L’episodio memorizza al più il verifier e la decisione utente. La prosa del worker non diventa memoria.

Scadenza: gli episodi sintetici sotto `%TEMP%` non vengono copiati. Gli episodi del progetto NEXUS restano nel ledger esistente, che è già append-only.
