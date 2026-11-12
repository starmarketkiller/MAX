# JV-07 — Local chat reliability

**Data misure:** 12 novembre 2026, 09:32–09:57 (Europe/Rome)
**Baseline:** commit `00e6d74` sul branch `cursor/jv06-local-chat-stabilization-1242`. Il manifest JV-06 coincide con i file su disco (0 differenze). Accesso al PC Windows confermato: Ollama `0.40.13`, RAM totale 19,85 GB.
**Modello:** `ministral-3:3b`. Non sostituito. `num_ctx` del gateway resta 8192.

# LOCAL_CHAT_STABLE

Una pausa oltre 5 minuti non scarica più il modello, e il riavvio di Ollama torna a rispondere. Il primo carico resta lento, circa 32 secondi, e ora rientra nel budget di lettura della chat.

Completamento: **96%**.

## 1. Prima

Configurazione trovata all’avvio: `OLLAMA_KEEP_ALIVE` effettivo 5 minuti, gateway con un solo timeout di 60 secondi sulla chiamata al modello. Il gateway non era in ascolto; è stato riavviato lo script esistente, senza tunnel nuovo.

| Prova | Esito | Tempo | Risorse |
|---|---|---|---|
| Warmup del gateway, modello non residente | ok | 35,2 s | — |
| Scadenza osservata | 09:37:02 | circa 5 minuti dopo l’ultimo uso | — |
| Alle 09:37:35, dopo l’inattività | modello assente | — | RAM libera 11,48 GB |
| Prima chat dopo l’inattività | ok | 33 234 ms | — |
| Tre chat a caldo | ok, ok, ok | 641 ms, 578 ms, 579 ms | working set `llama-server` 4,00 GB; RAM libera 7,72 GB |

Ogni chat a caldo spostava `expires_at` di altri 5 minuti. `size_vram` 0: il modello resta su CPU.

## 2. Dopo

`ollama serve` è stato avviato con `OLLAMA_KEEP_ALIVE=30m`. Il gateway in ascolto è il processo partito dal file aggiornato. Una chat attraverso il gateway ha fissato la scadenza alle 10:14:37, trenta minuti dopo, non cinque.

| Prova | Esito | Tempo |
|---|---|---|
| Carico a freddo via gateway, budget nuovo | ok | 31 422 ms, poi 31 391 ms e 32 250 ms |
| Tre risposte a caldo nella stessa serie | ok | 719 ms, 875 ms, 687 ms |
| Inattività di circa 6 minuti (09:44 → 09:50) | modello ancora residente, stessa scadenza 10:14 | — |
| Chat dopo quell’inattività | ok | 578 ms |
| Ollama fermato | health HTTP 200, `ollama_reachable: false`. Chat `OLLAMA_UNREACHABLE` | 2 109 ms |
| Ollama riavviato con 30 minuti | chat ok, scadenza 10:22 | 31 172 ms |
| Gateway fermato | `GATEWAY_CONNECT_ERROR` | 2 078 ms |
| Senza bearer, e con bearer errato | HTTP 401, HTTP 401 | — |
| Rate limit, testo vuoto | 429 entro 28 richieste; dopo 65 s la successiva è HTTP 400 | — |

Il testo del prompt non compare nei JSONL diagnostici di queste prove.

Permanenza indefinita (`OLLAMA_KEEP_ALIVE=-1`), misurata e poi tolta: la scadenza va all’anno 2319 e una chat del gateway non la riporta a 5 minuti. Con il modello residente la RAM libera era 8,15 GB e il working set di `llama-server` 3,54 GB. Non compromette questo PC (19,85 GB). Non è la configurazione lasciata accesa: trenta minuti restituiscono quei circa 4 GB dopo una pausa lunga, e il carico successivo resta nel budget di 90 secondi.

## 3. Configurazione consigliata

Lasciata attiva su questo processo e nella variabile utente di Windows:

`OLLAMA_KEEP_ALIVE=30m`

Per toglierla: `[Environment]::SetEnvironmentVariable("OLLAMA_KEEP_ALIVE", $null, "User")` e riavviare Ollama.

Il PC non è stato riavviato. Il server misurato è quello avviato qui con la variabile nel processo. Al prossimo accesso il collegamento di avvio deve ereditare la variabile utente; se il log di Ollama mostrasse ancora `5m0s`, il tray non l’ha passata al figlio.

Non cambiare `num_ctx` e non cambiare modello. Il passaggio misurato a `num_ctx` 2048 in JV-06 costava un ricaricamento da 58 secondi.

## 4. Patch

Solo `/v1/jarvis/chat`. `/interpret` resta sul timeout unico di 60 secondi.

| Tratto | Budget | Codice se fallisce |
|---|---|---|
| Connessione a Ollama | 5 s | `OLLAMA_UNREACHABLE` |
| Lettura, modello non residente | 90 s | `MODEL_LOADING_TIMEOUT` |
| Lettura, modello già residente | 90 s | `GENERATION_TIMEOUT` |
| Ollama spento | circa 2 s, misurati | `OLLAMA_UNREACHABLE` |
| Eccezione interna al gateway | immediata | `INTERNAL_ERROR`, senza testo dell’eccezione |
| Altro errore con Ollama raggiungibile | — | `MODEL_CALL_FAILED` |

Il client locale aspetta 100 secondi, così vede il codice del gateway invece di chiudere lui per primo. Un successo a 32 secondi torna a 32 secondi: il tetto non rallenta le risposte riuscite. Il messaggio Windows `WinError 10061` / «Rifiuto persistente» è classificato come Ollama irraggiungibile e non viene copiato nel codice di errore.

Test automatici: `51 passed` su gateway, client locale e `ministral_chat`. Nessuna route nuova. Il tunnel non è stato riaperto.

`MODEL_LOADING_TIMEOUT` e `GENERATION_TIMEOUT` sono coperti dai test con sonde finte. In questa sessione i carichi veri sono finiti in 31–33 secondi, quindi il timeout di lettura non è scattato dal vivo.

## 5. Contratto

`NEXUS_JV07_LOCAL_CHAT/JARVIS_STATUS_EXPORT_V1.schema.json` è la revisione 2. Lo schema JV-06 non è stato modificato.

Aggiunte obbligatorie: `revision` 2, `owner`, `scope` fisso `status-readonly`, `ttl_seconds` (1–300), `expires_at`, `session_generation`, `revoked`, `revoked_at`, `capabilities` obbligatoriamente vuoto. `missions.read` è fisso `false` e `authorized` è fisso vuoto. `additionalProperties` è false. Un campione con una capability o con missioni lette non valida. Nessun endpoint e nessun dato operativo collegato.

## 6. Manifest

`NEXUS_JV07_LOCAL_CHAT/MANIFEST.sha256`, calcolato dopo questo testo.

## 7. Punteggio e prossimi tre passi

| Voce | Punti |
|---|---|
| Prove prima, incluso lo scaricamento a 5 minuti | 25 / 25 |
| Confronto 5 minuti, 30 minuti, permanenza indefinita | 18 / 20 |
| Patch isolata e regressioni | 20 / 20 |
| Matrice reale (riavvio, fermi, autenticazione, rate limit) | 18 / 20 |
| Revisione del contratto, senza endpoint | 10 / 10 |
| Manifest, nessun push, modello e `num_ctx` invariati | 5 / 5 |
| **Totale** | **96 / 100** |

I due punti mancanti sul confronto sono il riavvio del PC, non eseguito. I due punti sulla matrice sono i timeout di carico e di generazione, distinti nel codice e nei test ma non forzati su un carico reale oltre 90 secondi.

Prossimi tre passi:

1. Al prossimo accesso a Windows, controllare che una chat lasci `expires_at` a circa 30 minuti. Se torna a 5 minuti, il tray non ha ereditato `OLLAMA_KEEP_ALIVE`.
2. Tenere `ministral-3:3b` e `num_ctx` 8192.
3. Quando il Control Center sarà collegato, leggere solo la revisione 2, in sola lettura, e scartare i record scaduti o revocati. Nessuna capability nuova.

Nessun push, merge o deploy.
