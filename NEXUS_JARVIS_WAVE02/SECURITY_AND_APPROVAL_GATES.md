# Sicurezza e autorizzazioni

Un PASS sintetico non autorizza il passo successivo.

| Gate | Esito di questa ondata | Manca |
|---|---|---|
| Gateway 8765, PID 7532 | Non modificato | Un sì prima di sostituirlo con lo streaming |
| Streaming su 8766 | Eseguito e processo chiuso | Il caricamento nella finestra |
| Token | Solo sintetico. Non compare nel log. Nessun `.env` aperto | — |
| Launcher `JarvisDesktop.vbs` | Non modificato | — |
| Ollama e modelli | Nessun cambio di configurazione, nessun download | — |
| Account Aider o ACL | Non creati. Comandi solo nel piano | Sì del proprietario e percorso Vault confermato |
| Aider reale | Non avviato | Account più test negativi |
| Dispatcher produttivo | Non avviato | Sì dedicato, dopo il lock multiprocesso |
| Worker reale, Vault, NEXUS reale | Non usati | — |
| Push, merge, deploy, Render, trading, cloud | Non eseguiti | — |
| Avvio automatico | Non registrato | — |
| JV-29, JV-30, JV-31 | Non riassegnati | Restano le missioni già nel backlog |

ID missione liberi a partire da JV-34. JV-25, JV-26, JV-27 e JV-28 restano gli ID di questa ondata.
