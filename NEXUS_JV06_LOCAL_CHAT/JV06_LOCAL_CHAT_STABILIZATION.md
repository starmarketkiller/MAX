# JV-06 — Local chat stabilization

**Data misure:** 11 novembre 2026, 22:11–22:20 (Europe/Rome)
**Macchina:** PC Windows locale. Ollama `0.40.13` su `127.0.0.1:11434`. Gateway già in ascolto su `127.0.0.1:8765`.
**Modello:** `ministral-3:3b` (3.8B, Q4_K_M). Non sostituito.
**GPU:** Intel HD Graphics 620. `size_vram` del modello residente: 0. Il runner è `llamacpp` al 100% su CPU.

# CHANGES_REQUIRED

La chat calda è utilizzabile e misurata. Il primo carico dopo uno scaricamento del modello sta sul bordo del timeout di 60 secondi del gateway: due prove sono passate (53,0 s e 55,5 s) e una è scaduta (60,1 s). Questo non è ancora `LOCAL_CHAT_STABLE`.

Completamento della missione: **91%** (86 punti su 95).

## 1. Stato verificato

| Controllo | Esito |
|---|---|
| Ollama raggiungibile | sì, versione 0.40.13 |
| `ministral-3:3b` in `ollama` | sì, dopo il ripristino del manifest già fatto prima di questa missione |
| Gateway `GET /v1/jarvis/health` | HTTP 200 |
| `POST /v1/jarvis/chat` a modello residente | HTTP 200, risposta non vuota |
| Client `scripts/jv01_local_chat.py` nel checkout di partenza | assente |
| JV-01 / JV-02 come codice | assenti su tutti i ref. L'unico materiale è documentale su `origin/cursor/jv00-jarvis-discovery-5198` (`JV01_LOCAL_CHAT_SPINE_PLAN.md`, roadmap JV-02). Nessun client da recuperare |

Il gateway, LocalBridge e il processo Ollama non sono stati riscritti. L'unica modifica al client esistente `server/jarvis_v1/ministral_chat.py` aggiunge `gateway_error`: il codice stabile già restituito dal gateway, senza il testo libero che segue i due punti. Il campo `error` usato da Telegram resta quello di prima.

## 2. Client

`scripts/jv01_local_chat.py` è una facciata. Carica il token già usato dal gateway (`NEXUS_LOCAL_INFERENCE_GATEWAY_TOKEN` in `LocalBridge/.env` o nell'ambiente) dentro la variabile che `ministral_chat.ask_mistral_direct` legge già, imposta l'URL di default `http://127.0.0.1:8765` e chiama quel client. Non c'è un secondo controllo di autenticazione e non c'è una chiamata diretta a Ollama nel percorso della chat.

Il JSONL diagnostico (`LocalBridge/jv01_chat_diag.jsonl`, gitignored) registra solo timestamp, latenza, esito, codici, stato HTTP e lunghezze. Il prompt, la risposta e il token non ci entrano. La prova live del CLI ha `diag_contains_prompt: false`.

Test automatici, senza modello: `22 passed` in `server/tests/test_jv01_local_chat_spine.py` e `server/tests/test_ministral_chat_v1.py`. Su questa macchina la temp dir di default di pytest nega l'accesso; la corsa usata è `--basetemp=.pytest_tmp/jv06`.

Prova reale del comando, modello non residente, 11 novembre 2026 ore 22:20 (Europe/Rome):

| Campo | Valore |
|---|---|
| exit code | 0 |
| latenza | 53 015 ms |
| caratteri della risposta | 7 |
| stderr | vuoto |
| prompt nello stdout o nel diag | no |

## 3. Benchmark

Prompt fisso di misura, non archiviato nelle prove: una riga che chiede la sola parola «locale». I numeri sono in `evidence_metrics.json`.

| Prova | Esito | Latenza |
|---|---|---|
| Cold, modello scaricato con `keep_alive: 0` | fallita, `GATEWAY_HTTP_5XX` / `MODEL_CALL_FAILED` | 60 109 ms |
| Warm 1, subito dopo | ok, la risposta contiene «locale» | 4 766 ms |
| Warm 2 | ok | 2 063 ms |
| Warm 3 | ok | 1 437 ms |
| CLI a freddo, dopo il riavvio di Ollama | ok | 53 015 ms |
| Chat dopo riavvio reale di Ollama | ok | 55 453 ms |
| Timeout client imposto a 1 s | `GATEWAY_TIMEOUT` | 1 016 ms |

Tempo al primo token, misurato con lo stream di Ollama perché il gateway chiama `stream: false` e non può esporlo:

| `num_ctx` | Primo token | Totale, 8 token |
|---|---|---|
| 8192 (valore del gateway) | 1 756 ms | 4 132 ms |
| 2048 | 57 791 ms | 60 437 ms |

Il salto a 57,8 s con `num_ctx` 2048 è un ricaricamento del modello, non una generazione più veloce. Abbassare il contesto non è un miglioramento gratuito: sforerebbe lo stesso timeout di 60 s.

Memoria durante il warm da 2,1 s: un campione, working set massimo 4 004 999 168 byte (3,73 GiB) sui processi `llama-server` e `ollama`. Il modello residente pesa 3 271 347 404 byte, con `size_vram` 0.

Timeout del gateway: 60 s (`NEXUS_LOCAL_INFERENCE_GATEWAY_TIMEOUT_SECONDS`, default attuale). È lo stesso limite che ha tagliato il cold da 60,1 s. Le due cold riuscite sono passate con un margine di circa 5–7 s.

### Configurazioni locali valutate, non applicate

- **Tenere il modello in RAM.** Ollama su questo processo scade il modello dopo circa 5 minuti (`expires_at` osservato). Il gateway non invia `keep_alive`, quindi vale il default del server. Allungare `OLLAMA_KEEP_ALIVE` prima di `ollama serve` evita di ricadere nel carico da ~53–60 s. Non è stato cambiato: sarebbe una modifica all'ambiente di Ollama, fuori dal perimetro.
- **`num_ctx` 2048.** Misurato, peggiora. Resta 8192.
- **GPU.** Non c'è una GPU discreta. Intel HD 620 non sta eseguendo il modello (`size_vram` 0). Non esiste una leva gratuita che sposti `ministral-3:3b` su GPU su questo PC.
- **Altro modello.** Non valutato come sostituto. Il bake-off resta la fonte della scelta.

## 4. Matrice di affidabilità

| Caso | Come | Esito |
|---|---|---|
| Richieste consecutive | 3 chat warm via gateway | 3/3 ok, 4,8 s poi 2,1 s poi 1,4 s |
| Modello non residente / prima richiesta | unload, poi chat | timeout gateway a 60,1 s, `MODEL_CALL_FAILED`. La richiesta successiva, a caldo, è ok |
| Ollama fermo | processo in ascolto su 11434 terminato | health HTTP 200 con `ollama_reachable: false`. Chat in 2,1 s, `GATEWAY_HTTP_5XX` / `MODEL_CALL_FAILED`. Nessun testo di prompt nel diag |
| Ollama riavviato | `ollama serve` di nuovo, poi chat | health 200, chat ok in 55,5 s. Il primo tentativo automatico non aveva fermato il processo: PowerShell aveva restituito l'elenco PID in UTF-16 e lo script leggeva zero PID. Il retest, con la decodifica corretta, ha fermato il PID 1996 |
| Timeout controllato | client a 1 s | `GATEWAY_TIMEOUT` a 1,0 s. Messaggio: «Tempo scaduto prima della risposta del modello locale.» |
| Risposta malformata | mock, body non JSON | `GATEWAY_INVALID_RESPONSE`. Non forzabile sul gateway vivo senza modificarlo |
| Autenticazione | senza bearer, bearer errato | HTTP 401 su chat e interpret, in locale e attraverso il tunnel |
| Rate limit | richieste autenticate con testo vuoto, quindi senza chiamata al modello | 429 entro 30 richieste; dopo 65 s la successiva torna HTTP 400 (`EMPTY_TEXT`), non 429 |
| Log diagnostici | file JSONL della sessione | il prompt non compare; il nome della variabile del token non compare |

Il 502 da timeout del modello arriva al client come `MODEL_CALL_FAILED`, non come timeout. Il messaggio italiano è comprensibile («modello locale non disponibile») ma più generico del guasto reale. Distinguere i due codici richiederebbe un cambiamento nel gateway, non fatto qui.

## 5. Audit del tunnel e dell'autenticazione

Il quick tunnel Cloudflare era già in esecuzione e inoltra solo verso `127.0.0.1:8765`. L'hostname non è riportato qui: sta in `LocalBridge/current_gateway_url.txt`, già gitignored. Nessuna credenziale è stata stampata.

| Richiesta sul tunnel | HTTP |
|---|---|
| `GET /v1/jarvis/health` | 200 |
| `POST /v1/jarvis/chat` senza bearer | 401 |
| `POST /v1/jarvis/interpret` senza bearer | 401 |
| `POST /v1/jarvis/chat` con bearer errato | 401 |
| `GET /api/tags` (API Ollama) | 404 |
| `POST /admin` | 404 |

Gli stessi 401 e 404 valgono in locale sul gateway. L'ordine nel codice è: percorso noto, poi bearer confrontato con `hmac.compare_digest`, poi rate limit (default 30 richieste al minuto), poi tetto di dimensione. Il log del gateway registra metodo, percorso e stato, non header e non body.

`/v1/jarvis/chat` e `/v1/jarvis/interpret` non sono utilizzabili senza il bearer. Non ci sono endpoint amministrativi. Ollama non è raggiungibile attraverso il tunnel.

`/v1/jarvis/health` è pubblico e, con Ollama fermo, risponde `{"ok": true, "ollama_reachable": false}`. È uno stato di liveness, non una chat e non un'azione. Le protezioni sulla chat ci sono: **non chiudere il tunnel** per questo audit. Il rischio che resta è quello già noto del quick tunnel: chi possiede l'URL e il token può consumare il modello locale, e l'URL cambia a ogni riavvio di `cloudflared`. Il token non va copiato nei log né nel Control Center.

## 6. Contratto proposto

`JARVIS_STATUS_EXPORT_V1.schema.json` e un campione in `JARVIS_STATUS_EXPORT_V1.sample.json`.

Il campione usa i soli fatti operativi di questa sessione (gateway locale su, modello su CPU, ultima latenza 53 015 ms). `missions.read` è `false` e `authorized` è vuoto: nessun ledger è stato letto e nessuna missione è stata esportata. Il Control Center non è collegato. Il contratto non ha campi per prompt, risposta, token o URL del tunnel.

## 7. Manifest

Gli SHA-256 dei file di questa missione sono in `MANIFEST.sha256`, calcolati dopo il testo di questo rapporto.

## 8. Punteggio e prossimi tre passi

| Voce | Peso | Punti |
|---|---|---|
| Client minimo sul gateway esistente, test verdi | 15 | 15 |
| Chat warm misurata | 15 | 15 |
| Cold start dentro il timeout del gateway | 15 | 6 |
| Matrice di affidabilità | 15 | 15 |
| Audit tunnel, senza nuovi endpoint | 10 | 10 |
| Contratto read-only, CC non collegato | 10 | 10 |
| Manifest | 5 | 5 |
| Nessun cambio di modello, nessuna riscrittura del gateway, nessun push | 10 | 10 |
| **Totale** | **95** | **86** |

86 / 95 = **91%**.

Prossimi tre passi:

1. Allungare la residenza di `ministral-3:3b` con `OLLAMA_KEEP_ALIVE` sul processo `ollama serve`, sopra i 5 minuti di default, così una frase dopo una pausa non ricasca nel carico da 53–60 s. Il modello resta `ministral-3:3b`.
2. Quando una modifica al gateway sarà autorizzata: timeout del modello sopra i 60 s, oppure un codice `GATEWAY_TIMEOUT` distinto da `MODEL_CALL_FAILED` quando la lettura verso Ollama scade.
3. Far leggere al Control Center solo `JARVIS_STATUS_EXPORT_V1`, in un compito successivo. Fino ad allora il contratto resta un file di proposta.

Nessun push, merge o deploy è stato eseguito.
