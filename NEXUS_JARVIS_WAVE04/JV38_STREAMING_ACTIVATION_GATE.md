# JV-38 — Gate di attivazione streaming

Stato del pacchetto: **READY_FOR_STREAMING_ACTIVATION**. Il PID 7532 non è stato sostituito. `NEXUS_STREAM_ACTIVATE` non è stato impostato.

## Provenienza

Wave 03 è il commit `49bf061`, messaggio "Record the Wave 03 streaming cancellation and the isolated queue candidate." La patch di questa wave parte da quel commit nel worktree `MAX-wave01`. Il processo sulla 8765 carica ancora `MAX-jv23`, non questo worktree.

## Fase 1

| Controllo | Esito |
|---|---|
| Commit e provenienza | `49bf061` verificato, worktree pulito prima di questa wave |
| Processo 8765 | PID 7532, padre PowerShell 21980. Nessun client TCP stabilito. Health 200 senza token |
| Finestra aperta | PID 2388, build `MAX-jv23`, argomento il `.env` autorizzato. PID launcher 10264 |
| Autenticazione | Sulla 8766, senza token: HTTP 401. Il log non contiene il token |
| Identità desktop | Streaming, primo token 16491 ms, totale 17760 ms. Risposta: "Sono Jarvis. Il motore locale che scrive le frasi è ministral-3:3b." |
| Telegram | Senza canale, JSON completo in 9729 ms. Campo `telegram`. Testo da assistente Mistral, non forzato su Jarvis |
| Interruzione | Primo byte a 17442 ms, marcatore `done: true` assente, `close()` in 0,00013 s |
| Deadline 0,05 s | Corpo `TIMEOUT`, `drained: false`, `upstream_closed: true`, stato `CANCELLED`, `close()` in 0,000327 s |
| Follow-up | 6046 ms, osservazione `follow_up_waited` |
| Route desktop | `window.send` chiama `send_stream` e `read_configured_stream`. Il sorgente non contiene `JARVIS_STREAM_GATEWAY` né `JV25S_SYNTHETIC_TOKEN` |
| Porta 8765 nel candidato | `port_allowed(8765)` è falso se il flag di attivazione è assente |

Il processo temporaneo sulla 8766 era il PID 20336, poi terminato, uscita 1. Ollama è rimasto il PID 8824. Il follow-up da 6046 ms non è una prova che il sampler si sia fermato. La prova registra la chiusura del socket.

## Finestra già aperta

Il PID 2388 tiene in memoria il client a risposta intera di `MAX-jv23`. Questa patch non entra in quel processo. Dopo un futuro scambio del gateway, quella finestra va chiusa e riaperta dal build che contiene questa route. Riaprire il collegamento `MAX-jv23` continuerebbe a aspettare un JSON unico. Aprire questo build prima dello scambio manderebbe NDJSON al gateway JV-24R, che non parla quel protocollo: la chat non andrebbe considerata pronta prima del sì.

I token compaiono nella riga di avanzamento mentre arrivano. La storia riceve la frase intera solo a `COMPLETED`. Un'interruzione resta `partial: true`, stato `CANCELLED`, con prefisso `[interrotta]`.

## Attivazione, non eseguita

Quando il proprietario lo dirà in modo esplicito:

1. Rileggere il listener sulla 8765. Se il comando non è più il gateway JV-24R, fermarsi.
2. Fermare solo quel PID Python. Non fermare 8824 e non chiudere la finestra prima di avere il nuovo health.
3. Avviare il modulo `jarvis_v1.performance.temp_stream_gateway` con porta 8765, `NEXUS_STREAM_ACTIVATE=1` e il token già usato dal launcher JV-24R. Il token non si stampa.
4. Health, 401 senza token, una frase desktop in streaming, un'interruzione con stato `CANCELLED`, una richiesta senza canale che resta telegram.
5. Chiudere il PID 2388 e aprire la finestra di questo build.

Se uno di questi passi fallisce, si usa `rollback_to_jv24r.ps1`. Lo script, non eseguito in questa wave, classifica il comando attuale come `already_jv24r` e in quel caso esce senza fermare il processo. Ferma solo un comando che contiene `temp_stream_gateway` o `nexus_stream_gateway`, poi rilancia `start_jv24r_gateway.ps1`.

Lo script storico `MAX-jv23\NEXUS_JV24T_GATEWAY_ACTIVATION\rollback_gateway.ps1` riporta il gateway originale sotto `MAX\LocalBridge`, non JV-24R. Non va usato per questo scambio.
