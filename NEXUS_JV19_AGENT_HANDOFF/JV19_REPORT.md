# JV-19 — Handoff degli agenti

**Ricognizione:** 13 novembre 2026 (Europe/Rome).
**Branch:** `cursor/jv19-agent-handoff-1242`, sopra `9a12ff6`.
**Perimetro:** progetto e inventario. Nessun connettore acceso, nessun invio, nessun pilota eseguito.

# READY_FOR_SYNTHETIC_HANDOFF_PILOT

Completamento di questa missione: **100%**. Esecuzione del pilota sintetico: **0%**. Invio automatico a ChatGPT: **0%**, stato `CHAT_RELAY_UNAVAILABLE`.

Jarvis ha già una coda, un ledger, un dispatcher, un ponte locale e un rendering di handoff. Il lavoro nuovo è una proiezione e un sidecar, non una seconda coda. Il pilota successivo può usare due worker simulati su uno stato temporaneo. Un agente reale, un provider e un messaggio verso ChatGPT o Telegram restano fuori finché non arriva un sì separato.

## Cosa si riusa

| Pezzo | Ruolo che resta suo |
|---|---|
| `TASK_MANIFEST_V1` | Intento del task. `additionalProperties` resta falso |
| `TaskQueue` | Unico stato canonico e unico `task_id` |
| `EventLedger` | Unica storia append-only |
| `RESULT_PACKET_V1` | Esito con confidence calcolata, non dichiarata dal modello |
| `task_handoff.py` | Rendering di task, result, handoff, verifier ed execution log |
| `DurableQueueDispatcher` | Claim, lease, e blocco di un `RUNNING` orfano senza replay |
| `LocalAgentBridgeV1` | Poll in uscita. Il backend non entra nel PC |
| `AGENT_CAPABILITY_REGISTRY_V1` | Registro. `integration_status` non si simula |
| `PREMIUM_BUDGET_POLICY_V1` | Gate del premium |
| Awareness JV-08 | Una coda assente è `QUEUE_ABSENT`. Un report assente è `REPORT_ABSENT` |
| Radar 03 | Piano di routing spento |
| Radar 07 | Aider delimitato, non agente autonomo |
| Grok Linux 01, commit `87bcaf1` | Accesso non ottenuto. Due Bot sullo stesso computer non sono indipendenti |

## Cosa non c’è

`GROK-LINUX-02`, `03` e `04` non hanno un commit né una directory. `CC-16`–`CC-24` non sono nell’albero di lavoro. `CC-00` e `CC-01` sono directory locali non tracciate: servono come inventario, non come codice attivo. Il file `task_queue_v1.json` non è presente. La sua assenza non è una missione fallita.

## Decisioni richieste

1. Autorizzare il pilota sintetico con due worker in-process e uno stato sotto `%TEMP%`, senza toccare la coda di produzione.
2. Tenere spento ogni connettore reale finché l’account, il costo e il permesso di quell’agente sono scritti.
3. Accettare che il riepilogo per ChatGPT sia un file redatto da leggere, non un messaggio inserito nella chat esistente.

## Prossimi tre passi

1. Con un sì separato, eseguire solo il pilota di `SYNTHETIC_PILOT_PLAN.md`.
2. Non pubblicare nel repository pubblico né Vault né evidenze private. Il riepilogo redatto resta locale finché non è approvato.
3. Non assegnare a Grok, Aider, Cursor Cloud, Codex o Claude un task sul repository prima del connettore e del permesso di quella corsia.

## Stop

Nessun push, merge, deploy o modifica a Render. Nessun collegamento a Telegram, ChatGPT o provider. Nessun segreto letto. Il Vault non è stato aperto. MT5 e il trading non sono stati toccati. Nessun agente ha ampliato i propri permessi.
