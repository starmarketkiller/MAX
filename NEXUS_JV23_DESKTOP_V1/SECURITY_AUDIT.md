# Sicurezza

| Requisito | Esito |
|---|---|
| Solo localhost per la chat di prova | La health e le due generazioni usano `127.0.0.1:8765` |
| Nessuna credenziale nei log | Il diagnostico della prova non contiene la frase dell’utente. Il token non è stato stampato né copiato nel worktree |
| Nessun accesso libero al disco | I documenti letti devono stare in `inbox` ed essere `.txt` o `.md`. Il Vault è un’azione sempre rifiutata |
| Nessun comando libero del modello | Le azioni passano da `permissions.decide`. Il testo della chat non è un comando |
| Dispatcher spento | Nessuna chiamata a `DurableQueueDispatcher`. La task sintetica resta un JSON con `submitted=false` |
| MAX e Vault | Il worktree riceve solo i file di questa missione. Il Vault non è stato aperto. Il checkout principale non è stato modificato |
| Render | Nessuna modifica |
| Errori | I codici del client esistente diventano frasi italiane |
| Stop di emergenza | Blocca invii e azioni nuove. Non pretende di fermare Ollama o altri processi |
| Windows | Nessuna associazione, nessun avvio automatico, nessun toast |
| iPhone e tunnel | Disabilitati. Nessun Telegram e nessuna socket verso Internet è stata aperta da questa missione |
| Agenti esterni | Non avviati |

Il prompt di sistema del gateway dice ancora che l’assistente è su Telegram. Cambiarlo modificherebbe anche quel canale. Non è stato fatto. Il contesto aggiunto dalla finestra è un argine nel client, non un permesso nuovo.
