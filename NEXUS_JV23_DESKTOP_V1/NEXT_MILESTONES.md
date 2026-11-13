# Dopo questa finestra

| Milestone | Dipende da | Prova | Blocco attuale |
|---|---|---|---|
| Accettazione dell’utente | Doppio clic di `JarvisDesktop.vbs` nel checkout che ha già `LocalBridge/.env` | Una frase scritta nella finestra e una risposta visibile | Il doppio clic non è stato eseguito |
| Avvio con Windows e recupero dopo un kill | Accettazione della finestra e un sì separato | Kill del processo, riapertura, seconda frase | Non autorizzato in JV-23 |
| Voce | Motore già presente, senza installazione | Una frase dal microfono e una risposta dallo speaker | Nessun modulo voce |
| Prompt del gateway neutro rispetto a Telegram | Sì separato, perché tocca anche la modalità diretta | Una risposta senza contesto aggiunto dal client | Non modificato |
| Guardia sui file nel dispatcher | Sì separato, come da JV-20 | Due task sullo stesso file | `claim_next` di produzione è invariato |
| iPhone | Canale autenticato e un sì | Una notifica redatta, Ollama non esposto | Interruttore spento |

Nessuna di queste milestone parte da sola al termine di questo rapporto.
