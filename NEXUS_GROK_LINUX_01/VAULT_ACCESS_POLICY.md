# Policy di accesso al Vault NEXUS

Il Vault che esiste in questo repository è la cartella `vault/`, un vault Obsidian descritto da `vault/README.md` come memoria JARVIS. Le cartelle di primo livello sono `00-Inbox`, `01-Trading`, `02-Business`, `03-Social` e `04-System`. Il README dichiara `01-Trading` popolato con dati reali. I corpi delle note non sono stati aperti in questa missione.

Il Vault di Grok Bot, quello delle password e delle carte in Settings → Vault, è un altro prodotto. Non è il Vault NEXUS e non va usato per portarvi le note di trading.

## Livelli

| Livello | Contenuto | Regola |
|---|---|---|
| PUBLIC | Fixture sintetiche, rapporti JV già pensati per la review, schema di export senza segreti | Possono andare a un agente remoto |
| RESTRICTED | Una nota scelta, ridotta al minimo, con l'autorizzazione esplicita di quella nota | Non si invia la cartella intera. Si toglie ogni account, percorso locale e dato di conto |
| PRIVATE | Credenziali, token, `.env`, holdout, numeri di conto, materiali non esportabili, e oggi l'intero `01-Trading` finché una nota non viene promossa | Non si esportano e non si incollano in chat |

`04-System` resta RESTRICTED come minimo: contiene prompt e convenzioni del sistema. Se una nota contiene una credenziale, quella nota è PRIVATE.

## Prima prova

Grok riceve solo fixture sintetiche o il pacchetto pubblico del commit di awareness, senza `vault/`. Nessun collegamento automatico al Vault. Nessuna nota di `01-Trading` è stata letta per preparare questa policy.
