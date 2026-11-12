# Provider LLM — ricerca del 12 novembre 2026

Le pagine sono state lette in questa data (Europe/Rome). Una quota gratuita di oggi non è un impegno per il mese prossimo. Dove due pagine ufficiali non coincidono, il numero resta non verificato. `anthropic.com/pricing` e la pagina prezzi Gemini in fetch diretto sono andate in timeout; i prezzi Gemini sotto arrivano dal testo della stessa pagina prezzi recuperato dalla ricerca, non da una seconda fonte.

Nessun account è stato creato. Nessuna chiave è stata usata. La disponibilità geografica «Italia» non è scritta nelle pagine lette: resta non dichiarata, non un sì.

## Ollama, locale

URL: l’installazione già in inventario, più la guida OpenHands sui modelli locali (`https://docs.openhands.dev/openhands/usage/llms/local-llms`, letta il 12 novembre 2026).

Modelli sul disco: `ministral-3:3b`, `gemma3:4b`, `qwen3:4b`, `qwen2.5:7b-instruct`, `qwen2.5:3b-instruct`. Qualità di coding misurata solo per Ministral, nelle prove T1–T3. Contesto effettivo: non ho alzato `num_ctx`. OpenHands scrive che il default Ollama 4096 non contiene neanche il suo system prompt e chiede almeno 22000; il modello che consiglia, Qwen3.6-35B-A3B (nota del 21 maggio 2026), non entra in 20 GB di RAM senza GPU. Protocollo: API Ollama e, per gli agenti, endpoint compatibile OpenAI su `/v1`. Prezzo token: 0. Carta: no. Dati: restano sulla macchina. Strumenti: l’API `generate` usata nel benchmark non chiama tool.

## OpenRouter

URL: `https://openrouter.ai/pricing`, `https://openrouter.ai/docs/api_reference/limits`, `https://openrouter.ai/docs/faq`, `https://openrouter.ai/docs/guides/routing/model-variants/free`.

Il piano Free elenca 25+ modelli gratuiti, 4 provider gratuiti, chat e API, 50 richieste al giorno, pagamento «No», budget di spesa «No». La variante `:free` costa 0 token. Sotto i 10 crediti acquistati: 20 richieste al minuto e 50 al giorno. Da 10 crediti: 20 al minuto e 1000 al giorno. Un fallback da un modello `:free` a uno a pagamento viene addebitato. La fee di piattaforma è 5,5% sui crediti del piano Standard, non sul singolo token, e i token restano al listino del provider. Il piano Free non ha routing EU. Contesto e prezzo dei singoli modelli gratuiti cambiano per endpoint: non sono stati enumerati qui. Carta non serve per restare a 0, e proprio per questo non esiste un tetto di spesa da attivare: il tetto è il contatore di richieste. Adatto a Jarvis solo come client OpenAI-compatibile dietro un allow-list di id `:free`.

## Google Gemini API

URL: `https://ai.google.dev/gemini-api/docs/pricing` e `https://ai.google.dev/gemini-api/docs/rate-limits`, testo del 12 novembre 2026.

Il free tier dichiara token di input e output gratuiti su alcuni modelli, e «Content used to improve our products» sul free tier. Gemini 4 Argon non è nel free tier. Sullo standard di `gemini-3.8-flash` la pagina segna input e output free, e a pagamento 0,75 / 3,75 USD per milione fino al 31 dicembre 2026, poi 1,50 / 7,50. `gemini-3.5-flash-lite` è free in input e output sullo standard, e a pagamento 0,30 input e 2,50 output per milione. Il grounding con Google Search, su quelle tabelle, è «Not available» nel free tier. I tetti RPM/RPD sono per progetto e si leggono in AI Studio; la pagina non pubblica un’unica tabella garantita. Un messaggio sul forum sviluppatori cita 5 RPM e 20 RPD per `gemini-3.8-flash` e 500 RPD per `gemini-3.5-flash-lite`: sono resoconti di un progetto, non una quota promessa. Il reset giornaliero documentato è mezzanotte Pacific. Il free tier non ha uno spend-cap (la cella è N/A). Carta non richiesta finché non si collega il billing. Protocollo: API Gemini, non OpenAI di default. I dati del free tier possono essere usati per migliorare i prodotti: un repository privato non ci va.

## GroqCloud

URL: `https://console.groq.com/docs/rate-limits`, `https://console.groq.com/docs/models.md`, `https://console.groq.com/settings/billing/plans`, `https://console.groq.com/docs/billing-faqs`.

Esiste un piano Free a 0 USD. Il Developer è pay-per-token, senza canone, e chiede una carta, un conto US o un addebito SEPA. Il Developer ha spend limit. Prezzi letti sulla pagina modelli, piano developer: `openai/gpt-oss-120b` 0,15 USD input e 0,60 output per milione, contesto 131072, completamento massimo 65536, limiti developer 250K TPM e 1K RPM. `openai/gpt-oss-20b` 0,075 e 0,30, stessa finestra, 250K TPM e 1K RPM. `qwen/qwen3.8-27b` 0,80 e 4,00, contesto 131072, completamento 16384.

Conflitto: la pagina rate-limits, nello stesso giorno, elenca `openai/gpt-oss-120b` a 30 RPM, 1K RPD, 8K TPM e 200K TPD, e una frase dice che i limiti mostrati sono la base del piano Developer. Quei numeri non sono quelli della pagina modelli. Non scelgo una delle due tabelle. La quota free precisa resta non verificata finché non si apre la pagina Limits di un account. I token in cache non contano nel rate limit, secondo la pagina rate-limits. Protocollo OpenAI-compatibile. Nessuna frase letta parla dell’Italia.

## Cloudflare Workers AI

URL: `https://developers.cloudflare.com/workers-ai/platform/pricing/`, «Last updated Oct 20, 2026».

10.000 Neuroni al giorno gratis, reset 00:00 UTC, poi errore sul piano Free. Oltre, il piano Paid costa 0,011 USD per 1.000 Neuroni e mantiene i 10.000 giornalieri. Esempio di listino: `@cf/meta/llama-3.2-1b-instruct` 0,027 USD per milione di input e 0,201 di output. `@cf/openai/gpt-oss-20b` 0,200 e 0,300. `@cf/qwen/qwen2.5-coder-32b-instruct` 0,660 e 1,000. Alcuni modelli, tra cui Kimi K2.6, GLM 5.2 e DeepSeek V4 Flash, richiedono un metodo di pagamento. Non c’è un hard cap in euro: il free si ferma ai Neuroni, il paid continua a fatturare. Protocollo: binding Workers o REST Cloudflare, non l’API Jarvis attuale.

## GitHub Models

URL: `https://docs.github.com/en/github-models/about-github-models`.

Ritirato il 30 luglio 2026. Playground, catalogo, API e BYOK non sono più disponibili. Non è un provider. Copilot è un prodotto diverso.

## GitHub Copilot

URL: `https://docs.github.com/en/copilot/get-started/plans`, `https://docs.github.com/en/copilot/concepts/billing-and-usage/individuals/billing`, `https://docs.github.com/en/copilot/reference/copilot-billing/models-and-pricing`, `https://github.com/features/copilot/plans`.

Free: 0 USD, senza carta, solo selezione automatica del modello, 2000 completamenti al mese secondo la pagina billing. Il numero di crediti chat del Free non era nella porzione recuperata. Pro: 10 USD al mese, 1000 crediti base più 500 flex, totale 1500. Pro+: 39 USD, 3900 più 3100, totale 7000. Max: 100 USD, 10000 più 10000, totale 20000. 1 credito = 0,01 USD. Superata l’inclusa, l’uso continua a fatturare. Non è un hard cap. I modelli Claude pubblicati nel listino Copilot, prezzi per milione di token, includono Haiku 4.5 a 1,00 input e 5,00 output, Haiku 5.5 a 0,10 e 0,50 sotto i 100K di input, Sonnet 5 e Sonnet 5.5 a 2,00 e 10,00, Opus 5.5 a 4,00 e 20,00, Fable 5 a 10,00 e 50,00, Fable 5.2 a 8,00 e 40,00, più cache write. Sono prezzi Copilot, non il listino Anthropic. Free e Student non scelgono il modello. La matrice che assegna ogni Claude a Pro o Pro+ non è sopravvissuta all’estrazione del testo: non la ricostruisco. La pagina marketing di Pro+ dice accesso ai modelli premium, incluso Opus.

## Cosa non è stato aperto

Il listino diretto Anthropic. Qualsiasi pagina di un rivenditore non ufficiale. Qualsiasi proxy.
