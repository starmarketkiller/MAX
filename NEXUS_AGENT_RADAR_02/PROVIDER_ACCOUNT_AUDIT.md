# Audit degli account — tre provider

**Verifica:** 12 novembre 2026, pomeriggio (Europe/Rome).
**Base:** commit `1a7076fe9febbfe5ad105775dd3ce8916659632e` (`1a7076f`), branch di partenza `cursor/agent-radar-01-1242`. Il manifest di `NEXUS_AGENT_RADAR_01/` è stato ricalcolato: 12 righe, tutti gli hash coincidono.
**Metodo:** presenza di nomi di variabili e di cartelle. Nessun valore di chiave è stato letto, stampato o copiato.

## Baseline già misurata

`NEXUS_AGENT_RADAR_01/BENCHMARK_RESULTS.md` resta la misura di `ministral-3:3b` (id `cb991b54b022`, 3,0 GB). T1 parziale a 69,80 s, T2 difetto individuato e frase tagliata a 23,64 s, T3 correzione con assert poi eseguito verde a 8,83 s. Costo 0. Quelle prove non sono state ripetute.

`ollama list` mostra ancora gli stessi cinque modelli. Una richiesta a `http://127.0.0.1:11434/api/version` non ha risposto entro 3 secondi. Il runtime HTTP locale non è stato riavviato.

## Chiavi e configurazioni

| Nome cercato | Processo | Ambiente utente | Ambiente macchina |
|---|---|---|---|
| `OPENROUTER_API_KEY` | assente | assente | assente |
| `GEMINI_API_KEY` | assente | assente | assente |
| `GOOGLE_API_KEY` | assente | assente | assente |
| `GOOGLE_GENAI_API_KEY` | assente | assente | assente |
| `GROQ_API_KEY` | assente | assente | assente |
| `OPENAI_API_KEY` | assente | assente | assente |

Cartelle assenti nel profilo utente: `.openrouter`, `.gemini`, `.groq`, `.config/openrouter`, `AppData/Roaming/gcloud`.

Nessun account di questi tre provider risulta configurato su questo PC. Il Vault non è stato aperto. Il gateway Jarvis, Trading e il Control Center non sono stati toccati.

## Conseguenza

Una chiamata gratuita richiederebbe registrazione, accettazione dei termini e una chiave nuova. Per Gemini, dal territorio italiano, i termini aggiuntivi citati sotto possono richiedere anche il billing. Queste azioni non sono state fatte. I tre provider restano fuori dal benchmark.
