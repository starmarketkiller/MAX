# NEXUS 60 — riepilogo operativo

Misura: 2026-12-10 20:16:02 Europe/Rome. Fonte: ledger della missione NEXUS-60-JUDGE.
Il Control Center resta la proiezione research-memory. Questa pagina non e' una seconda dashboard.

## Missioni

- Completata e rivista: NEXUS-60-JUDGE stato coda COMPLETED, verdetto reviewer APPROVE, gate ACCEPTED.
- In corso: nessuna.
- Bloccate: Launcher V2 assente; dispatcher permanente non avviato; Claude, Cursor e Codex non qualificati come esecutori.
- Percorso di questa missione: completato. Servizio permanente: non avviato.

## Agenti e risorse

- Lease: FREE. Ollama API raggiungibile: True. Chiamate modello di questa missione: 0.
- Codex sul PATH: False. Cursor agent sul PATH: True.
- MetaTester: 2. TeamViewer service: 1.
- Costo aggiuntivo: 0 EUR.

## Evidenze

- Righe rilette: 32. Verdetti rivisti diversi dall'originale: 9.
- Checkpoint invariato: True. SHA256 0dd5c9beada886bad9122e2d7416917b5d796d347c1c9d625276133ab4f8a452.
- Evidenza SHA256 ceee9f037fb5b353fa44f351c5d36b2137f95b142ae3f52cc0d13c9ff81035ba.
- Watcher ha letto 13 eventi e approved_by_watcher e' False.
- Hash check: COMPLETED.

## Decisioni richieste all'Owner

- Nessuna approvazione simulata. Il reviewer e' un processo separato.
- La prossima voce di backlog non parte da sola.

## Prossima attivita identificata

- BACKLOG_AIDER_FILE_PARAMETER: verificare il parametro file di Aider. next_authorized=None. Avviata: False.

## Riconciliazione

- task_queue: INTEGRATED. TaskQueue.claim_next usato da questa missione.
- router: INTEGRATED. process_task chiama route e seleziona TIER0.
- durable_dispatcher: IMPLEMENTED. presente nel processo Uvicorn, non avviato.
- event_ledger: INTEGRATED. append-only JSONL con fsync, non atomico con la coda.
- event_watcher: INTEGRATED. DeliveryWatcher usato in questa missione; non approva e non resta avviato.
- launcher_v2: MISSING. nessun componente con quel titolo; i launcher JV-ORCH restano sparsi.
- local_agent_bridge: IMPLEMENTED. trasporto in uscita, nessun listener, non usato da questa missione.
- context_engine: IMPLEMENTED. pacchetti di contesto gia' usati dal cognitive window.
- capability_registry: IMPLEMENTED. registro vault e capability.py; gli esterni restano non qualificati.
- knowledge_vault: IMPLEMENTED. vault leggibile; uso operativo degli agenti ancora nel backlog.
- resource_lease: ACTIVE. file lock esistente, non acquisito perche' non c'e' un modello.
- reviewer: INTEGRATED. processo separato con NEXUS_CLAIM_TOKEN.
- local_models: ACTIVE. Ollama resta installato; questa missione non lo chiama.
- claude_cursor_codex: BLOCKED. nessun esecutore esterno qualificato e raggiungibile per questa missione.
- control_center: IMPLEMENTED. proiezione research-memory, non le missioni di questa coda.

## Backlog preservato

- Aider: parametro file. OpenCode: provider Ollama locale. Vault operativo.
- GOKU: bundle e integrazione. Telegram e Render. OpenJarvis contro il Core.
- NEXUS REAL LIFE: 348 quesiti. Recupero storico delle conversazioni. IV Walls e ricerche trading.

## Progresso reale

- 32 risposte gia' registrate rilette. 9 verdetti rivisti diversi dall'originale. Le risposte e i verdetti nel checkpoint non sono stati riscritti.
- Chiamate a modello: 0. Costo: 0 EUR.
- Reviewer pid 14984, decisione APPROVE. Ricalcola la stessa funzione in un processo separato e la confronta con un contratto fisso.

## Preparazione

- Inventario usato per il percorso piu' corto: azione deterministica gia' nel router, senza un secondo orchestratore e senza avviare Uvicorn.

## Integrazione riuscita

- Obiettivo autorizzato, coda, router TIER0, executor deterministico, evidenza, controllo hash, watcher, reviewer, ledger e reader gate.
- Consegna: HISTORICAL_ACCEPTED. Il watcher ha inoltrato la prossima voce con approved false.

## Blocchi

- Il dispatcher permanente non e' stato avviato.
- Launcher V2 non esiste in questo worktree.
- Codex non e' sul PATH. Cursor agent e' sul PATH ma non e' un esecutore qualificato. Ollama risponde all'API e non e' stato chiamato.
- La prossima attivita non e' autorizzata e non e' partita.
- Coda e ledger non sono una sola transazione.

## Lavoro da rivedere

- T-NEW-04 B: PASS -> PARTIAL.
- T-NEW-04 C: FAIL -> PARTIAL.
- T-NEW-04 E: PASS -> PARTIAL.
- X-02 A: FAIL -> PASS.
- X-02 B: FAIL -> PASS.
- X-03 A: FAIL -> PASS.
- X-03 B: FAIL -> PASS.
- X-04 A: FAIL -> PARTIAL.
- X-04 B: FAIL -> PARTIAL.
- Aider resta FAIL: il parametro file non e' stato rieseguito.
- OpenCode resta FAIL: il provider Ollama locale non e' qualificato.
