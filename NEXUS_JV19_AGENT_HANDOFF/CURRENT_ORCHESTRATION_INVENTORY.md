# Inventario dell’orchestrazione esistente

Lettura del 13 novembre 2026 sul branch `cursor/jv19-agent-handoff-1242`. Il codice citato è quello del checkout. I rapporti Grok stanno sul branch `cursor/grok-linux-01-1242`, commit `87bcaf1`, e non sono stati copiati qui.

## Jarvis V1 e i due gateway

`server/jarvis_v1/gateway.py` valida `JARVIS_MESSAGE_V1` e `JARVIS_RESPONSE_V1`. Non sceglie un agente e non scrive la coda.

`LocalBridge/nexus_local_inference_gateway.py` è un altro confine: l’unica porta prevista fra Render e Ollama su `127.0.0.1:11434`. Non importa `TaskQueue`, ledger o shell. Una richiesta può al massimo ottenere un JSON da Ollama. Questa missione non ha chiamato né l’una né l’altra porta.

Il servizio Jarvis, il floor, le notifiche e l’adattatore Telegram esistono. L’adattatore sa inviare un testo se il token è nell’ambiente. Il recapito non è stato verificato. CC-00 lo aveva già segnato come non verificato. Qui non è stato inviato nulla.

## Coda, ledger, dispatcher

`TaskQueue` persiste `server/orchestrator_v1/runtime_state/task_queue_v1.json`. Il file non c’è. Gli stati canonici sono `CREATED`, `QUEUED`, `RUNNING`, `WAITING_DEPENDENCY`, `WAITING_APPROVAL`, `WAITING_PROVIDER`, `COMPLETED`, `FAILED`, `BLOCKED`, `ESCALATION_REQUIRED`, `WAITING_REVIEW_PROVIDER`, `CANCELLED`, `PROPOSAL_ACCEPTED`, `PROPOSAL_REJECTED`. Una transizione assente dall’elenco viene rifiutata.

`submit` rifiuta un `task_id` duplicato. `submit_idempotent` lega la chiave a tenant e owner e rifiuta la stessa chiave con un’impronta diversa. `claim_next` prende un solo `QUEUED`, scrive `dispatch_claim` con lease e non cambia lo stato in `RUNNING`: il passaggio a `RUNNING` resta dell’orchestratore. `recover_orphaned_running` porta ogni `RUNNING` a `BLOCKED` dopo un riavvio e vieta il replay automatico. Il dispatcher durable ha concorrenza 1, lease di 900 secondi e, se un’eccezione arriva mentre il task è `RUNNING`, lo blocca con `DISPATCH_EXECUTION_AMBIGUOUS`.

Il ledger è JSONL append-only, schema `NEXUS_EVENT_V1`. È la fonte di «cosa è successo». È separato dal ledger di trading di `04_EVENT_LEDGER_SPEC.md`.

`RESULT_PACKET_V1` calcola `HIGH` solo se verifier, test, artefatti, schema, provenienza e assenza di contraddizione sono tutti veri. Il testo di un modello non assegna la confidence.

`task_handoff.py` rende `task.md`, `result.md`, `handoff.md`, `verifier_report.json` e `execution_log.jsonl` dallo stato già canonico. Dichiara di non essere un nuovo store. Gli alias `WAITING_REVIEW`, `UNKNOWN` e gli altri sono documentazione: non rinominano gli stati.

## Ponte e worker locali

`LocalAgentBridgeV1` è outbound-only. Un client autenticato fa poll, prende un lease ed esegue un handler delimitato. Le capacità sono `complex_code_change` e `bounded_read_only_analysis`. Non esiste un primitivo shell generico. Gli stati del job sono `QUEUED`, `LEASED`, `FAILED`, `COMPLETED`.

`free_coding_worker.py` non sceglie il modello. Valida una proposta, la prova in un workspace isolato e la rimanda al gate di approvazione. Il tetto è 4 file, 80.000 byte e 2 comandi di test. `local_bounded_task_handler.py` oggi copre il template in sola lettura e non scrive sul repository.

Il routing scritto in `docs/architecture/18_ORCHESTRATOR_AGENT_ROUTING_V1.md` resta la policy dei tier 0–4. Il premium è escalation. Il registro agenti ha `integration_status` con il vincolo esplicito di non simularlo.

`premium_budget_policy.py` è fail-closed. `FREE_ONLY` non apre mai un provider a pagamento. Un livello sconosciuto non lo apre.

## Awareness

JV-08 legge la coda senza costruirla, così l’assenza del file resta `QUEUE_ABSENT`. JV-09 ha rivisto quel confine. Una missione senza report è `REPORT_ABSENT`, non `FAILED`. Se coda e report discordano, lo stato è `CONTRADICTORY`.

## Radar 01–07

| Radar | Commit o presenza | Fatto riusabile |
|---|---|---|
| 01 | presente | Inventario locale del 12 novembre. Ollama e Ministral provati. Codex CLI assente dal PATH. Claude Code installato, chiamata non eseguita |
| 02 | presente | Benchmark cloud `NOT_RUN`. Routing proposto e spento |
| 03 | presente | `NEEDS_ACCOUNT_AUTHORIZATION`. OpenRouter, Groq e Gemini senza chiave. Gemini escluso da Jarvis per i termini EEA |
| 04 | presente | Piano Aider. Installazione allora non autorizzata |
| 05 | presente | Aider 0.86.2 nel virtualenv temporaneo. T3 applicato. T1 infedele. Il virtualenv non è una sandbox |
| 06 | presente | Progetto del secondo pilota. Esecuzione allora a zero |
| 07 | `9a12ff6` | Pilota sintetico delimitato, 100% delle tre prove, zero violazioni. Aider non promosso |

## Grok e Control Center

Grok Linux 01, commit `87bcaf1`: verdetto `NEEDS_GROK_ACCESS`, completamento 64%. Ricerca e coding `NEEDS_TESTING`. Attestazione `NEEDS_EXTERNAL_KEY_CUSTODY`. Nessuna prova T1–T3. Due Bot dello stesso utente condividono disco e credenziali di terminale. I rapporti 02, 03 e 04 non esistono in questo repository.

CC-00 e CC-01 sono sul disco e non sono committati su questo branch. Descrivono coda, ledger, dispatcher, bridge e Telegram come presenti, con il recapito Telegram non verificato. CC-16–CC-24 non sono nell’albero di lavoro. Il Vault non è stato aperto per cercarli. La loro assenza qui non è un fallimento di quelle missioni.

## Architetture precedenti da non rifare

Il piano desktop `docs/NEXUS_OPERATIONAL_CORE_DESKTOP_PLAN_V1.md`, il nucleo di progress T05 e i pilot in `staging/nexus_operational_core_v1` sono copie di prova. Una seconda copia dello stesso SHA non è un secondo agente. Il masterplan V4.1 lascia il council e l’auto-miglioramento nello stato progettuale. JV-19 non aggiunge un council.
