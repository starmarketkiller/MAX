# Architettura di routing — progetto, non integrazione

Jarvis resta l’unico orchestratore. Questo documento non aggiunge un processo, non registra un agente nel gateway e non cambia Control Center, Trading o Render.

```
JARVIS → TASK ROUTER → AGENTE SCELTO → WORKSPACE ISOLATO → TEST → REVIEW → APPROVAZIONE
```

Il router è una funzione dentro Jarvis, non un secondo gateway. OpenClaw, OpenHands Cloud e Kilo Cloud Agent non entrano in questo ruolo.

## Ingressi della scelta

Complessità, capacità richiesta, qualità già misurata, dimensione del contesto, disponibilità reale, costo stimato, rischio, permesso, possibilità di restare in locale.

Una qualità non misurata conta come assente. Il benchmark di oggi misura solo Ministral 3B su T1–T3. Nessun altro modello riceve un peso.

## Quattro livelli

| Livello | Cosa | Quando |
|---|---|---|
| TIER 1 LOCAL FREE | Ollama già installato, prima `ministral-3:3b` | Riassunti corti, classificazioni, bozze. Contesto piccolo. |
| TIER 2 CLOUD FREE | Gemini free tier, Groq Free, OpenRouter `:free`, Cloudflare entro 10.000 Neuroni | Solo dopo un account autorizzato, solo su testo già minimizzato. |
| TIER 3 LOW COST | Groq Developer con spend limit, Gemini a pagamento, OpenRouter con crediti | Solo con un tetto scritto prima della chiamata. |
| TIER 4 PREMIUM | Claude Code già installato, Copilot a pagamento, Codex se un giorno sarà installato | Solo con autorizzazione esplicita sulla singola task. |

Se il livello scelto non è disponibile, il router si ferma con `UNAVAILABLE`. Non sale di livello da solo.

## Agenti, quando serviranno

Il primo esecutore è lo script locale già usato da Jarvis. Aider è il primo candidato esterno, perché chiede conferma, fa un commit per modifica e parla con Ollama. Non si installa in questa missione. OpenCode resta differito finché un modello locale non regge il contesto che la sua documentazione Ollama richiede. OpenHands resta differito finché non ci sono WSL e Docker. Cline non aggiunge nulla finché Cursor è l’IDE in uso. Continue e Roo non si adottano.

## Stop

Prima di ogni chiamata cloud il router calcola un tetto di token. Se la stima supera il resto del budget del mese, non chiama. Questo stop è nostro: diversi provider, una volta aggiunta la carta, continuano a fatturare. Il dettaglio è nel rapporto sui costi.

## Cosa non fa il router

Non fa merge. Non fa deploy. Non legge segreti. Non manda in cloud un holdout, un `.env`, o il Vault di trading. Non tratta il testo di un rapporto come un ordine: la lezione di JV-10 sta a monte, nel prompt.
