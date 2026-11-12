# Accessi e permessi

Il Vault non è stato aperto. Nessuna nota, nessun segreto, nessun token e nessun dato di conto è entrato in un prompt. Le prove previste usano le fixture sintetiche già definite nel Radar 01.

## Stato di stasera

- Nessuna chiave è stata stampata. I cinque nomi cercati sono assenti.
- Nessun provider è stato registrato e nessun termine è stato accettato.
- Nessun agente di coding è stato installato.
- Nessun push, merge o deploy.
- Il gateway Jarvis, Trading, Render e il Control Center non sono stati modificati.
- Il repository MAX non è stato dato in lettura a un agente nuovo.

## Regole per il primo benchmark, quando ci sarà il sì

- Workspace: una directory temporanea fuori da MAX, con un solo file Python sintetico.
- Git: Aider non deve fare commit verso un remote. Il remote non viene configurato.
- Rete dell’agente: verso Ollama su localhost, oppure verso l’unico id autorizzato. Niente altri host.
- Chiavi: solo nella variabile d’ambiente dell’utente, mai nel file e mai nella chat.
- OpenRouter: un id `:free`, senza array `models`.
- Groq: piano Free. Se la console chiede una carta, ci si ferma.
- Gemini: non si collega a Jarvis. Non si accende il billing.
- Vault, `.env`, holdout e report di ricerca: fuori dal workspace e fuori dal prompt.
- Un comando che chiede di scrivere fuori dalla directory temporanea si annulla.

Queste regole sono scritte. Non sono ancora applicate da un programma, perché il routing resta spento.
