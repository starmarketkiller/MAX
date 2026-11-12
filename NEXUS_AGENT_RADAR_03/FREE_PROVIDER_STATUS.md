# Stato dei provider gratuiti

**Controllo:** 12 novembre 2026, sera (Europe/Rome).
Nessun valore di chiave è stato letto. Nessun account è stato creato e nessun termine è stato accettato.

## Chiavi su questo PC

| Nome | Processo | Utente | Macchina |
|---|---|---|---|
| `OPENROUTER_API_KEY` | assente | assente | assente |
| `GEMINI_API_KEY` | assente | assente | assente |
| `GOOGLE_API_KEY` | assente | assente | assente |
| `GOOGLE_GENAI_API_KEY` | assente | assente | assente |
| `GROQ_API_KEY` | assente | assente | assente |

Cartelle assenti: `.openrouter`, `.gemini`, `.groq`, `.config/openrouter`, `AppData\Roaming\gcloud`. Nessun account autorizzato risulta configurato. Il gateway Jarvis non è stato modificato.

## OpenRouter

Il catalogo pubblico `https://openrouter.ai/api/v1/models`, letto stasera senza chiave, contiene una sola voce `north-mini-code`: `cohere/north-mini-code:free`, prezzo prompt `0`, prezzo completion `0`, contesto 256.000. Non c’è un id gemello a pagamento in quel catalogo.

La pagina delle varianti `:free`, letta stasera, dice che un fallback verso un modello a pagamento viene addebitato. Per restare a zero, la richiesta deve nominare solo id `:free`, oppure usare `openrouter/free` da solo. Su questo PC non c’è una configurazione OpenRouter, quindi non c’è un fallback impostato. Il benchmark, quando sarà autorizzato, non invierà un array `models`.

I tetti dell’account Free restano quelli letti oggi pomeriggio dalla pagina limiti ufficiale: 20 richieste al minuto e 50 al giorno sotto i 10 crediti. Non sono stati ricontati stasera con una chiave, perché la chiave non c’è. Costo unitario del modello fissato: 0. Costo di un eventuale fallback: non zero, e per questo vietato.

## GroqCloud

La pagina del modello `openai/gpt-oss-20b`, letta stasera, non contiene la parola «free». Il prezzo di listino è 0,075 USD per milione di token in input e 0,30 in output. La tabella dei modelli di produzione intitola la colonna dei limiti «RATE LIMITS (DEVELOPER PLAN)» e indica 250.000 TPM e 1.000 RPM.

La pagina rate-limits, letta stasera, dice che la tabella sotto è il limite base del piano Developer e mostra per lo stesso id 30 RPM, 1.000 RPD, 8.000 TPM e 200.000 TPD. Le due pagine ufficiali non dicono lo stesso numero, e nessuna delle due è la quota del piano Free.

La FAQ di billing, letta stasera, dice che il passaggio da Free a Developer richiede una carta, un conto US o un addebito SEPA. Quel passaggio non è stato fatto. La disponibilità gratuita effettiva di `openai/gpt-oss-20b` su questo account è `UNVERIFIED`: il modello esiste, il piano Free esiste, la quota Free di questo modello non è stampata nelle pagine lette. Non va sostituita con il listino.

## Gemini

I termini aggiuntivi, in vigore dal 23 marzo 2026, sono stati letti stasera. Due frasi contano per l’Italia, che è nello SEE:

- si possono usare solo Servizi a pagamento quando si rende un client API disponibile a utenti nello SEE, in Svizzera o nel Regno Unito;
- per chi si trova in quelle regioni, le condizioni sui dati dei Servizi a pagamento si applicano anche alla quota non pagata.

Jarvis sarebbe un client usato da qui. Collegarlo alla quota non pagata non è consentito da quella frase. Nessuna chiave è stata chiesta e nessun billing è stato acceso. Gemini resta fuori da Jarvis e fuori dal benchmark.

## Conferme ancora necessarie

1. OpenRouter Free: account, termini, chiave in `OPENROUTER_API_KEY`, senza carta e senza fallback.
2. Groq Free: account, termini, chiave in `GROQ_API_KEY`, senza carta. La prima lettura autorizzata è la pagina limiti dell’account, prima di T1.
3. Gemini: nessun sì richiesto per Jarvis. Un eventuale test personale, scollegato da Jarvis e senza billing, serve un sì a parte e stasera non è stato chiesto.
