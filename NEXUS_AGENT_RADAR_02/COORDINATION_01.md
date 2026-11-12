# Agent Radar 02 — ricontrollo del 12 novembre 2026

**Ora:** sera del 12 novembre 2026 (Europe/Rome), dopo le 17:31.
**Workspace:** `C:\Users\User\ClaudeWork\MAX-RADAR-02`.
**Branch:** `cursor/agent-radar-02-three-provider-benchmark-1242` a `3d4ae2d`, più i file di questo ricontrollo.
**Baseline:** Radar 01 `1a7076f`, Radar 02 `3d4ae2d`. I due manifest precedenti coincidono con i file. Il working tree di partenza era pulito.
**Budget speso:** 0 euro. Nessuna chiamata cloud. La baseline Ministral 3B non è stata ripetuta.
**Avanzamento di questa track:** 87%.

# NEEDS_ACCOUNT_AUTHORIZATION

Le chiavi `OPENROUTER_API_KEY`, `GROQ_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY` e `GOOGLE_GENAI_API_KEY` sono assenti da processo, utente e macchina. Non ho creato account, non ho accettato termini, non ho inserito una carta e non ho attivato il billing.

## Catalogo e prezzi riletti

OpenRouter, catalogo pubblico `https://openrouter.ai/api/v1/models` letto in questa sessione: 16 modelli con prompt e completion a `0`, 13 con suffisso `:free`, 14 con `tools` tra i parametri. `cohere/north-mini-code:free` ha contesto 256000, tools sì, prezzi `0` e `0`. La pagina del modello lo descrive come Free, servito da Cohere, con tool calling. `openrouter/free` è nel catalogo a prezzo zero ed è un router: lo script non lo usa.

Groq, pagine ufficiali rilette in questa sessione:

- Il piano Free sulla pagina billing è a 0 dollari, per build e test. Il passaggio a Developer chiede carta, conto USA o addebito SEPA.
- La pagina del modello `openai/gpt-oss-20b` pubblica 0,075 dollari per milione in input e 0,30 in output, contesto 131072, output massimo 65536. Tool use, browser search, code execution e JSON sono elencati. Il tool use overview dice tool locali e built-in sì, tool paralleli no.
- La pagina rate limits dice che la tabella stampata è la base del piano Developer: per `openai/gpt-oss-20b` indica 30 RPM, 1K RPD, 8K TPM, 200K TPD. La pagina modelli, colonna Developer, indica 250K TPM e 1K RPM. Le due pagine ufficiali non dicono gli stessi numeri. I limiti numerici del piano Free non sono in quella tabella.

Una chiamata Groq a costo effettivo zero non è dimostrata. Il benchmark resta `NOT_RUN`.

Gemini, pagine ufficiali rilette in questa sessione:

- L’Italia è nell’elenco delle regioni di AI Studio e della Gemini API.
- Il listino ha una colonna Free Tier. `gemini-3.5-flash-lite`, `gemini-3.6-flash` e `gemini-3.8-flash` hanno input e output «Free of charge» su quella colonna, e «Used to improve our products: Yes». `gemini-4-argon` è segnato «Not available» sul free tier.
- I termini addizionali, efficaci dal 23 marzo 2026, distinguono Unpaid Services (AI Studio e quota non pagata) e Paid Services. Per SEE, Svizzera e Regno Unito la clausola sui dati dei Paid Services si applica anche alla quota non pagata. La stessa pagina dice che un API client reso disponibile a utenti nello SEE può usare solo Paid Services.
- La FAQ di billing in spagnolo dice che il livello gratuito e quello pagato sono offerti in molte regioni, SEE incluso.

Per un Jarvis che chiama l’API per un utente in Italia, la clausola sull’API client resta aperta e impedisce di trattare Gemini come provider gratuito di questa track. Il billing non è stato attivato. Nessuna chiave è stata chiesta ad AI Studio.

## Script

`scripts/benchmark_t1_t3.py` contiene gli stessi tre compiti sintetici del piano Radar 01: il riassunto dei finding pubblici di JV-09, `average([2, 4])` con il `- 1`, e la patch da verificare fuori dal repository. Tetti 180, 120 e 220 token, timeout 75 secondi, temperatura 0. Il modo predefinito non apre socket: in questa sessione ha stampato nove righe `NOT_RUN` e `calls: 0`. `--run` richiede `NEXUS_RADAR_AUTH=yes`, la chiave già nell’ambiente, un solo id modello, e si ferma se il modello restituito è diverso o se il costo nel payload è sopra zero. Non c’è una lista `models` di fallback.

`scripts/check_no_secrets.py` ha percorso il deliverable e ha stampato `NO_SECRET_PATTERN`.

Il router verso Jarvis resta spento. Nessun provider è collegato al gateway.

## Classifica

Con zero chiamate cloud la classifica misurata resta quella della baseline locale, con i limiti già scritti: T1 parziale a 69,80 s, T2 parziale a 23,64 s, T3 con assert verde a 8,83 s. Nessun modello gratuito cloud ha un posto in documentazione, analisi, correzione, qualità/tempo o fallback. Quei posti restano vuoti.

## Prossimi tre passi

1. Un sì o un no per un account OpenRouter Free creato dall’utente, chiave solo in `OPENROUTER_API_KEY`, prova solo su `cohere/north-mini-code:free`.
2. Un sì o un no per un account Groq Free senza strumento di pagamento. La prova parte solo se la console mostra costo effettivo zero per `openai/gpt-oss-20b`. Il piano Developer, che ha un prezzo pubblicato, resta fuori.
3. Un sì o un no solo per una verifica personale di AI Studio, senza billing. Collegare Gemini a Jarvis per un utente nello SEE richiede prima una lettura della clausola Paid Services, e questa track non la considera libera.
