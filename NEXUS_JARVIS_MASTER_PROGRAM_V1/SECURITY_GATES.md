# Gate di sicurezza

| Gate | Condizione per superarlo | Stato |
|---|---|---|
| Collaudo identità | Autorizzazione esplicita, porta 8766, token sintetico, PID 1504 intatto | In attesa |
| Sostituzione del gateway 8765 | PASS di JV-24S e un sì diverso dal collaudo | Chiuso |
| Prompt o privilegi dal client | Già rifiutati nel codice `cfa579e` per `system`, `prompt` e `profile` | Verificato in test, non nel processo vivo |
| Worker reale | Piano JV-26 più autorizzazione dedicata | Chiuso |
| Memoria confermata | Salvataggio manuale delle quattro categorie. Una risposta non scrive il profilo | Attivo nel desktop |
| Notifiche e avvio di Windows | Consenso separato | Chiuso |
| Provider cloud, account, chiavi | Sì separato e termini accettati dal proprietario | Chiuso |
| Render, trading, MT5, Vault | Fuori da questo programma | Chiuso |
| Review Grok | Review indipendente ancora aperta, rapporti non presenti nel worktree | Chiuso |
| Percentuale V1 | Solo una prova ripetibile, senza mock, per ciascuno dei dieci criteri | 3/10 |

Un revisore non vede la soluzione prima di una review cieca. Due worker sullo stesso Windows non contano come isolamento. Un virtualenv non conta come sandbox. Un JSON che dichiara il proprio mittente non è autenticazione.
