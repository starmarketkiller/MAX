# JV-38 — Attivazione streaming

Attivazione eseguita il 13 novembre 2026 alle 16:04:49, Europe/Rome. Il codice in esecuzione è il commit `6e20af4` sul branch `cursor/jv-wave04-1242`, dopo `c63e3aa`. Quel commit aggiunge al health `ollama_reachable` e la porta reale, così la finestra continua a leggere lo stesso campo.

## Prima dello scambio

| Controllo | Esito |
|---|---|
| Gateway | PID 7532, `C:\Users\User\ClaudeWork\MAX-jv23\LocalBridge\nexus_local_inference_gateway.py` |
| Commit del checkout JV-24R | `dbb5373`, file del gateway pulito |
| Padre | PowerShell PID 21980, `start_jv24r_gateway.ps1` |
| Ollama | PID 8824, HTTP 200 su `/api/tags`. Health del gateway: `ollama_reachable` true |
| Client TCP sulla 8765 | solo Listen, nessuna connessione Established |
| Finestra | PID 2388 ancora aperto, non chiuso da questa procedura |
| Rollback | `rollback_to_jv24r.ps1` riconosce il marcatore JV-24R e rilancia `start_jv24r_gateway.ps1` |

Il token autorizzato è stato letto dal file già in uso e passato solo nell'ambiente del nuovo processo. Non è stato copiato in un altro file e non è stato stampato.

## Processo nuovo

| Pezzo | Valore |
|---|---|
| PID | 19680 |
| Comando | `python.exe -m jarvis_v1.performance.temp_stream_gateway` |
| Codice | worktree `C:\Users\User\ClaudeWork\MAX-wave01`, commit `6e20af4` |
| Porta | `127.0.0.1:8765` |
| PID 7532 | assente |
| PID 21980 | uscito insieme al vecchio launcher |
| Ollama | ancora PID 8824 |

## Prove

| Prova | Risultato |
|---|---|
| Health | 200, `ok` true, `ollama_reachable` true, `port` 8765 |
| Senza token | HTTP 401 |
| Desktop in streaming | primo token a 43784 ms, frase completa a 45110 ms. Token `Sono`, ` qui`, ` per`, ` aiut`, `arti`, `.`, poi `COMPLETED`. Testo: «Sono Jarvis. Il motore locale che scrive le frasi è ministral-3:3b.» |
| Telegram, senza canale | 11514 ms, campo `telegram`, stato `COMPLETED`. Il testo resta di Mistral |
| Timeout 0,05 s | HTTP 504, `drained` false, stato `CANCELLED`. `close()` del socket in 0,000119 s |
| Log | il token non compare |

Il follow-up che nelle wave precedenti aveva atteso circa 6 s non è stato ripetuto. La chiusura del socket e lo stato `CANCELLED` sono registrati. L'arresto immediato del campionamento dentro Ollama non è dimostrato.

Il rollback non è stato eseguito: le prove sono passate.

## Finestra

La finestra PID 2388 è ancora il client di `MAX-jv23` e non mostra i token. Non è stata chiusa.

Per vedere lo streaming, chiudi quella finestra e apri:

`C:\Users\User\ClaudeWork\MAX-wave01\JarvisDesktop.vbs`
