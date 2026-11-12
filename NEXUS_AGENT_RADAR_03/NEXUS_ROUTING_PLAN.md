# Piano di routing

Proposta spenta. Nessuna corsia è stata collegata al gateway, all’orchestratore o al Control Center.

L’ordine di scelta, quando il routing sarà autorizzato, è dall’alto verso il basso. Si scende solo se la corsia superiore non può fare quel compito. Il premium non parte da solo.

| Corsia | Chi | Quando | Blocco attuale |
|---|---|---|---|
| LOCAL_FAST | `ministral-3:3b` via Ollama | riassunti corti, bozze, T3 già verde sul difetto sintetico | il tetto di token taglia T1 e T2 |
| FREE_CLOUD | prima `cohere/north-mini-code:free` da solo; poi `openai/gpt-oss-20b` solo se la quota Free dell’account è scritta | testo sintetico o pubblico, un tentativo | account e chiavi assenti |
| FREE_CODING_AGENT | Aider in un repository temporaneo, modello Ollama | una modifica e un test su fixture | non installato |
| LOW_COST | un id a pagamento economico, con tetto di spesa, solo dopo le tre corsie sopra | un compito che le corsie gratuite non chiudono | non scelto e non autorizzato |
| PREMIUM_REVIEW | il revisore già in uso, una volta, su un diff piccolo | review che le corsie precedenti non sanno fare, e solo con un sì | non attivata |

Gemini non ha una corsia. I termini del 23 marzo 2026 non lo mettono in Jarvis da questo paese senza Servizi a pagamento.

Regole della corsia FREE_CLOUD, da applicare al momento dell’implementazione e non ora:

- un solo id per richiesta;
- niente array di fallback;
- niente `openrouter/free`, perché sceglie lui il modello;
- stop al primo errore, senza ritentare su un id a pagamento;
- dati sintetici o già pubblici.

Il piano non accende nulla.
