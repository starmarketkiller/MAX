# JV-08 — Project awareness, read-only

**Osservazione:** 12 novembre 2026, 12:18–12:32 (Europe/Rome).
**Base:** `2ffd695` sul branch `cursor/jv07-local-chat-reliability-1242`. Il lavoro sta su `cursor/jv08-project-awareness-1242`.
**Non toccati:** gateway, client JV-07, modello Ollama, Trading, MT5, SPA del Control Center, backend su Render. Nessuna route nuova. Nessun push.

# READY_FOR_INDEPENDENT_REVIEW

Le tre skill leggono solo fonti autorizzate e, se un dato manca, lo dichiarano. Il modello locale ha ricevuto il pacchetto, ma quattro chiamate si sono chiuse a 90 secondi senza una frase del modello. La risposta consegnata è il pacchetto, non un testo inventato.

Completamento: **86%**.

## 1. Inventario

| Fonte | Dove | Verifica | Ultima osservazione | Esito |
|---|---|---|---|---|
| Repository | checkout principale, `.git/HEAD` | verificata, locale | 12 novembre 2026, lettura del file HEAD | branch di questa missione |
| Worktree | `.git/worktrees`, 11 directory con HEAD | verificata, locale | stessa lettura | nomi soltanto, contenuto non aperto |
| Rapporti Claude/Cursor | `NEXUS_JV06_LOCAL_CHAT` (11 novembre, 22:21), `NEXUS_JV07_LOCAL_CHAT` (12 novembre, 09:58) | riportata dal file, locale | mtime del file | testi non copiati nel pacchetto, solo passi estratti da JV-07 |
| Control Center | `NEXUS_CC00_DISCOVERY` (11 novembre, 12:51), `NEXUS_CC01_INTEGRATION` (11 novembre, 13:01) | riportata dal file, locale | mtime | l’ultimo file per data è l’architettura CC-01 |
| Missioni | `server/orchestrator_v1/runtime_state/task_queue_v1.json` | verificata, locale | 12 novembre 2026 | file assente. Stati possibili restano quelli di `TaskQueue.STATES` |
| Ledger Jarvis | `event_ledger_v1.jsonl` nella stessa directory | verificata, locale | stessa lettura | file assente. Il codice del ledger non è stato eseguito in scrittura |
| Backend NEXUS su Render | citato nel documento CC-01 | riportata, remota | non contattata | nessuna credenziale usata |
| Gateway locale | `127.0.0.1:8765/v1/jarvis/health` | verificata, locale | durante le prove | HTTP 200, Ollama raggiungibile |
| Manifest | SHA-256 di JV-06 e JV-07 | file locali | già presenti | non ricalcolati qui |
| Tunnel Cloudflare | non avviato | non osservato | — | nessuna skill esposta |
| Trading e MT5 | non aperti | non osservati | — | percorsi `.env`, `MQL5/` e segreti rifiutati |

Codex non risulta in esecuzione nei dati letti. Senza la coda non si può dire che sia fermo: lo stato è `UNAVAILABLE`, limite `QUEUE_ABSENT`.

## 2. Skill

Pacchetto isolato `server/jarvis_v1/awareness/`. Non registra HTTP. Non costruisce `TaskQueue`, perché il costruttore creerebbe la directory di runtime. Legge il JSON se c’è.

Ogni chiamata esige un `ReadGrant`: identità, sessione, generazione, skill consentite. Una sessione non legge il pacchetto di un’altra. Una grant revocata non esegue nulla.

| Skill | Input | Fonte |
|---|---|---|
| `get_nexus_status` | nessuno | HEAD, worktree, coda, passi di JV-07, ultimo rapporto CC, health locale |
| `list_active_missions` | nessuno | coda esistente; stati attivi = `STATES` meno i terminali |
| `get_mission_report` | `TASK_…`, `JV-NN`, `CC-NN` o l’ultimo CC | record della coda e, se presente, il markdown consentito |

Un `..`, uno slash o un `.env` non aprono file. Il pacchetto non copia `action_params`. Se coda e rapporto dichiarano stati diversi, il risultato è `CONTRADICTORY` e restano entrambi. Se la data supera la soglia, il limite è `STALE` o `REPORT_STALE`. Senza id, lo stato è `AMBIGUOUS` e il modello non viene chiamato.

## 3. Prova sul modello

Domanda: «Jarvis, a che punto siamo con NEXUS?». Il pacchetto era `AVAILABLE`, fonte `local-inventory`, limite `QUEUE_ABSENT`.

Quattro chiamate al gateway già in ascolto, ciascuna chiusa a 90,0 secondi con `OLLAMA_UNREACHABLE`. Subito dopo, «Rispondi solo: locale.» ha risposto in 2,7 secondi. Ollama rispondeva ancora su `127.0.0.1:11434`. Il codice di errore è quello già emesso dal gateway quando la lettura lunga non si conclude; il gateway non è stato modificato.

La frase consegnata, senza il modello, è stata: stato `AVAILABLE`, fonte `local-inventory`, timestamp del pacchetto, limite `QUEUE_ABSENT`. Nessun id di missione e nessuna percentuale.

«Quali missioni sono bloccate?» non chiama il modello: la coda manca e la risposta è `UNAVAILABLE`.

## 4. Test

`server/tests/test_jv08_awareness.py`: 9 passed.

Coprono progetto presente, missione bloccata, rapporto assente, fonti in disaccordo, dato vecchio, domanda ambigua, percorso e segreto rifiutati, timeout della fonte, sessioni isolate, grant revocata, invenzione del modello scartata, export senza capability. Il pacchetto non contiene `OrderSend` né un handler HTTP.

## 5. Contratto

Il campione `JARVIS_STATUS_EXPORT_V1.sample.json` valida la revisione 2 di JV-07. Owner `jarvis-local-awareness`, scope `status-readonly`, TTL 60 secondi, `session_generation` 1, `revoked` false, `capabilities` vuoto, `missions.read` false. `resident` è false: questa skill non ha letto `/api/ps`. Nessun collegamento alla SPA.

## 6. Manifest

`NEXUS_JV08_AWARENESS/MANIFEST.sha256`.

## 7. Punteggio e prossimi tre passi

| Voce | Punti |
|---|---|
| Inventario con locale/remoto e data | 15 / 15 |
| Tre skill, grant e percorsi | 20 / 20 |
| Test di sicurezza | 20 / 20 |
| Prova sul modello locale | 6 / 15 |
| Export revisione 2 | 10 / 10 |
| Nessuna scrittura, nessuna superficie nuova | 15 / 20 |
| **Totale** | **86 / 100** |

I punti mancanti sono la frase del modello, che non è arrivata entro il budget di lettura già presente, e il fatto che la coda reale non esiste ancora su questo PC.

Prossimi tre passi:

1. Far completare la frase di stato entro il budget di 90 secondi, senza alzare i timeout del gateway.
2. Quando esisterà `task_queue_v1.json`, le stesse skill elencheranno le missioni bloccate. Fino ad allora la risposta resta `QUEUE_ABSENT`.
3. Il Control Center, più avanti, può leggere solo la revisione 2. I payload di missione restano fuori da quel documento.
