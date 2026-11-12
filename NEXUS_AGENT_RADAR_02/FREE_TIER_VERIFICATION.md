# Verifica dei tier gratuiti

**Data:** 12 novembre 2026 (Europe/Rome).
Una riga è gratuita solo se si può usare senza acquisto obbligatorio. La registrazione e l’accettazione dei termini restano comunque un’autorizzazione, anche quando la carta non serve.

## OpenRouter

Fonti lette oggi: `https://openrouter.ai/pricing`, `https://openrouter.ai/docs/guides/routing/model-variants/free`, `https://openrouter.ai/docs/api_reference/limits` (già nella missione 01, stesso giorno), `https://openrouter.ai/privacy`, `https://openrouter.ai/docs/guides/privacy/provider-logging`, `https://openrouter.ai/providers`, catalogo pubblico `https://openrouter.ai/api/v1/models` senza chiave.

Il piano Free ha pagamento «No», fee di piattaforma N/A, budget di spesa «No», routing in base alla policy dati «No», routing EU «No». I modelli `:free` costano 0. Il tetto è 20 richieste al minuto e 50 al giorno se l’account ha acquistato meno di 10 crediti; da 10 crediti il tetto giornaliero diventa 1000. I tentativi falliti contano nel tetto giornaliero. Un fallback da `:free` a un modello a pagamento viene addebitato. `openrouter/free` ricade solo su modelli gratuiti.

Il catalogo pubblico, letto oggi, ha restituito 16 voci con prezzo prompt e completion a 0. La pagina prezzi dice «25+ free models»: i due conteggi non coincidono, quindi l’elenco operativo è quello dell’API, non lo slogan.

| Id | Contesto | Tool nel catalogo | Nota |
|---|---|---|---|
| `baidu/ernie-5.5-flash-preview:free` | 1.024.000 | sì | testo |
| `cohere/north-mini-code:free` | 256.000 | sì | testo, moderato |
| `dots-studio/dots-3-note-preview:free` | 512.000 | sì | testo e immagine |
| `google/gemma-4-26b-a4b-it:free` | 262.144 | sì | testo, immagine, video |
| `google/gemma-4-31b-it:free` | 262.144 | sì | testo, immagine, video |
| `liquid/lfm-2.5-2.6b:free` | 65.536 | sì | completamento massimo 8.192 |
| `liquid/lfm-3-1.7b:free` | 262.144 | sì | completamento massimo 8.192 |
| `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | 256.000 | sì | multimodale |
| `nvidia/nemotron-3-ultra-550b-a55b:free` | 1.000.000 | sì | il più usato nella classifica OpenRouter di novembre 2026 |
| `nvidia/nemotron-3.5-lightning:free` | 1.000.000 | sì | testo |
| `nvidia/nemotron-3.5-super-vl:free` | 1.000.000 | sì | testo, immagine, video |
| `recursive/flint-v1.0:free` | 262.144 | sì | testo |
| `thinkingmachines/inkling-2-small:free` | 1.048.576 | sì | testo e immagine |
| `openrouter/free` | 200.000 dichiarati | sì | router, non un modello fisso |
| `google/lyria-3-clip-preview` | 1.048.576 | no | uscita anche audio, prezzo 0, id senza `:free` |
| `google/lyria-3-pro-preview` | 1.048.576 | no | come sopra |

API compatibile OpenAI. I tool passano se il modello li dichiara. La pagina prezzi dice che OpenRouter non addestra sui dati dei clienti, e che lo ZDR è disponibile su ogni piano. La stessa pagina, nella tabella del piano Free, segna «Data Policy-Based Routing» come assente. Le due frasi restano affiancate. La tabella provider segna NVIDIA con addestramento sui prompt e conservazione; Cohere senza addestramento e con conservazione di 30 giorni. Un agente autonomo può chiamare l’API. Sul piano Free non c’è un tetto in euro: il fermo è il contatore di richieste. La carta non è obbligatoria per restare su `:free`. L’account e i termini sì.

Nessuna pagina letta dichiara un blocco per l’Italia. Il piano Free non offre routing dentro l’UE.

## Google Gemini API

Fonti lette oggi: `https://ai.google.dev/gemini-api/docs/pricing`, `https://ai.google.dev/gemini-api/docs/rate-limits`, `https://ai.google.dev/gemini-api/docs/available-regions`, `https://ai.google.dev/gemini-api/docs/function-calling`. La pagina `https://ai.google.dev/gemini-api/terms` è andata in timeout.

L’Italia è nell’elenco delle regioni in cui API e AI Studio risultano disponibili. Il free tier, sulla pagina prezzi, dichiara token gratuiti su alcuni modelli e l’uso dei contenuti per migliorare i prodotti. `gemini-3.8-flash` e `gemini-3.5-flash-lite` risultano gratuiti in input e output sullo standard. A pagamento, fino alle date scritte sulla pagina: Flash 0,75 / 3,75 USD per milione fino al 31 dicembre 2026; Flash-Lite 0,30 / 2,50. Il grounding di ricerca non è nel free tier di quelle tabelle. I tetti RPM e RPD sono per progetto, in AI Studio, e la pagina non pubblica un numero unico garantito. Il reset documentato è mezzanotte Pacific. Lo spend-cap del free tier è N/A. Il tier 1, dopo il collegamento di un billing account, ha un tetto di spesa di 10 USD ogni 10 minuti e un cap di billing di 250 USD.

La function calling è documentata: il modello propone nome e argomenti, l’applicazione esegue la funzione. Il code execution è segnato gratuito sulla tabella degli strumenti; il computer use no.

Clausola territoriale, non riaperta sul testo legale perché la pagina termini è in timeout. Sul forum sviluppatori Google è citato il testo: per chi si trova nello SEE, in Svizzera o nel Regno Unito, le condizioni di uso dei dati dei Paid Services si applicano anche alla quota non pagata. Un dipendente Google, il 1 dicembre 2025, ha scritto che agli utenti di quelle regioni vengono offerti solo Paid Services e che abilitare Cloud Billing sposta il progetto al tier 1. Fonte: `https://discuss.ai.google.dev/t/clarification-on-only-paid-services-for-eea-ch-uk/107860`. Da questo PC, in Italia, la quota gratuita senza billing non è quindi stabilita. Finché quel punto non è chiarito sull’account, Gemini non entra nella colonna «gratis senza acquisto».

## GroqCloud

Fonti lette oggi: `https://console.groq.com/docs/your-data`, `https://console.groq.com/docs/billing-faqs`, `https://console.groq.com/docs/tool-use/overview`, `https://console.groq.com/settings/billing/plans`. Prezzi e finestre di contesto restano quelli letti lo stesso giorno da `https://console.groq.com/docs/models.md` nella missione 01. La tabella rate-limit di `https://console.groq.com/docs/rate-limits` è quella della missione 01.

Il piano Free è a 0 USD. La carta serve per passare al Developer (carta, conto US o addebito SEPA). Il Developer ha spend limit ed è pay-per-token, senza canone.

Prezzi developer già letti: `openai/gpt-oss-20b` 0,075 USD input e 0,30 output per milione, contesto 131.072, completamento massimo 65.536. `openai/gpt-oss-120b` 0,15 e 0,60, stessa finestra. `qwen/qwen3.8-27b` 0,80 e 4,00, contesto 131.072, completamento 16.384.

Conflitto ancora aperto: la pagina rate-limits elenca `openai/gpt-oss-120b` a 30 RPM, 1.000 RPD, 8.000 TPM e 200.000 TPD, mentre la pagina modelli indica per il Developer 250.000 TPM e 1.000 RPM. Nessuna delle due tabelle è stata promossa a «limite free ufficiale» .

Tool: la pagina overview dice che tutti i modelli ospitati supportano il tool use locale. `openai/gpt-oss-20b` e `openai/gpt-oss-120b` hanno anche i tool built-in, eseguiti sui server Groq, e non il parallel tool use. I built-in non sono disponibili sugli endpoint regionali. API compatibile OpenAI (`/openai/v1/chat/completions`).

Dati: in modo predefinito Groq non conserva input e output delle inference. Può conservarli fino a 30 giorni per affidabilità o abuso. Lo ZDR si attiva nei Data Controls. I dati conservati stanno in bucket GCP negli Stati Uniti. Nessuna pagina letta elenca un blocco per l’Italia.

Un agente può chiamare l’API. Il piano Free si ferma ai rate limit, non a una cifra in euro. Senza la tabella free etichettata in modo univoco, il volume gratuito di `gpt-oss-20b` resta non quantificato.
