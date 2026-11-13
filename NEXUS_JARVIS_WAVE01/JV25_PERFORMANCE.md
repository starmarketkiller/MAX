# JV-25 — prestazioni

**Stato:** PARTIAL.
**Commit di base:** `dbb5373`. La patch non è nel processo PID 7532.
**Prontezza V1:** resta 3/10. Questa misura non aggiunge un punto.

## Percorso

Desktop `ask_mistral_direct` → `POST /v1/jarvis/chat` sul gateway → `ollama_worker.call_local_model` con `stream: false` → risposta intera → guard del canale desktop.

Il collo di bottiglia è la generazione del modello. Preparare la richiesta e costruire il prompt stanno sotto un millisecondo. Dodici turni aggiungono 660 caratteri e 0,012 ms. Non spostano i 9–18 secondi osservati a modello residente.

| Fase | Misura | Come |
|---|---|---|
| Preparazione HTTP | 0,287 ms | Oggetto richiesta costruito, non inviato |
| Prompt senza cronologia | 0,008 ms, 1 536 caratteri | Funzione locale |
| Prompt con 12 turni | 0,020 ms, 2 196 caratteri | Funzione locale |
| Health del gateway vivo | 66,9 ms, HTTP 200 | Sola lettura, PID 7532 invariato |
| Modello residente | `ministral-3:3b` | `GET /api/ps`, nessun caricamento |
| Generazione calda già osservata | 9 032 ms senza canale, 17 625 ms desktop | JV-24T, non ripetuta |
| Generazione fredda già osservata | 56 359 ms | PONG del 13 novembre, non ripetuta |
| Riscaldamento già osservato | 3,79 s | Log JV-24T |
| Primo token sulla route viva | Non disponibile | `stream` è false |
| Primo token della patch candidata | 0,01 s su uno stream finto | Nessun modello chiamato |
| CPU/RAM del campione | Ollama PID 8824, 27,8 MB e 12,7 s di CPU. Gateway PID 7532, 30,7 MB e 1,2 s di CPU | Un campione, senza nuova generazione |

Il working set di `ollama.exe` non mostra il peso dei tensori. Non ho stimato la RAM della GPU.

Timeout attuali: il client aspetta 100 s, il gateway classifica connect, caricamento e generazione. La patch candidata non accorcia questi tetti e non aggiunge un provider.

## Patch candidata

`server/jarvis_v1/performance/stream_candidate.py` non è importata dal gateway. Senza autorizzazione non apre l'iteratore, quindi non fa partire la generazione. Se il contatore grafico fallisce, i chunk restanti vengono comunque letti. Il testo di attesa dice i secondi e non afferma che un token sia arrivato.

Lo streaming proposto tiene l'autenticazione com'è: il token resta sull'header della richiesta e questa patch non lo legge. La qualità delle frasi non cambia finché il prompt e il guard del canale desktop restano quelli di `cfa579e`.

## Test

Eseguiti: 4 test in `test_jv25_chat_path.py`. Benchmark sintetico in `jv25_benchmark.json`.

Solo proposti: confronto fra modelli, misura del primo token reale, attivazione dello streaming su una porta diversa dalla 8765.

## Rischi e autorizzazioni

Un benchmark di generazione sulla 8765 allungherebbe le risposte del proprietario. Non è stato fatto. Manca l'autorizzazione per provare la patch su una porta temporanea.

## Prossime tre azioni

1. Autorizzare uno stream sintetico end-to-end su `127.0.0.1:8766`, senza fermare il PID 7532.
2. Mostrare il primo token nella finestra solo dopo quel PASS.
3. Non scaricare modelli e non cambiare `num_ctx` prima di un confronto separato.
