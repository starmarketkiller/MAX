# Autorizzazione dei provider

Nessun account è stato creato. Nessun termine è stato accettato. Nessuna chiave è stata letta: i nomi `OPENROUTER_API_KEY`, `GROQ_API_KEY`, `GEMINI_API_KEY` e `GOOGLE_API_KEY` sono assenti da processo, utente e macchina.

## OpenRouter

In questa sessione, dopo le 20:53 (Europe/Rome), il catalogo pubblico, senza chiave, ha ancora una sola voce `north-mini-code`: `cohere/north-mini-code:free`, prezzo prompt `0`, prezzo completion `0`, contesto 256.000.

La configurazione preparata, e non scritta su disco, è una richiesta con quel solo id. Non c’è un array `models`. La pagina delle varianti `:free`, letta nella missione 03, dice che un fallback verso un id a pagamento viene addebitato. `openrouter/free` non si usa, perché sceglie lui il modello.

Per crearla serve un sì. Il sì autorizza solo l’account Free, la chiave fuori dalla chat, e T1–T3 su quell’id. Non autorizza crediti né una carta.

## Groq

La pagina modelli, riletta stasera, contiene `openai/gpt-oss-20b` e la colonna `RATE LIMITS (DEVELOPER PLAN)`. La parola «free» non compare. Il listino resta 0,075 USD e 0,30 USD per milione di token. La pagina dei rate limit, letta nella missione 03, dichiara la propria tabella come base del piano Developer e riporta altri numeri.

La quota Free di questo modello non è garantita dalle pagine pubbliche. Per la regola di questa missione non è stata fatta alcuna richiesta. Un sì futuro autorizza prima la lettura della pagina limiti dell’account. Se quella pagina non mostra costo zero per la prova, le chiamate non partono e non si passa al Developer.

## Gemini

I termini, riletti stasera, in vigore dal 23 marzo 2026, dicono due cose che chiudono lo scenario NEXUS dall’Italia:

- si possono usare solo Servizi a pagamento quando si rende un client API disponibile a utenti nello SEE, in Svizzera o nel Regno Unito;
- per chi si trova in quelle regioni, le condizioni sui dati dei Servizi a pagamento si applicano anche alla quota non pagata, incluso AI Studio.

Jarvis sarebbe quel client. Non si collega. Il billing non si accende. Non si chiede una chiave in questa missione.
