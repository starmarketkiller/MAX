# Attivazione del gateway, 13 novembre 2026

Ore Europe/Rome, dopo le verifiche e lo scambio.

## Prerequisiti

| Controllo | Esito |
|---|---|
| Commit di partenza | `d18811a` su `cursor/jv-wave05-1242` |
| Listener | PID 19680, avviato alle 16:04:49, comando `temp_stream_gateway` |
| Client sulla porta | Nessuna connessione oltre l'ascolto |
| Ollama | PID 8824, lasciato in esecuzione |
| Deadline | `STREAM_DEADLINE_S = 90`, non modificata |
| Rollback | `NEXUS_JARVIS_WAVE04/rollback_to_jv24r.ps1` presente |
| Versione precedente | `MAX-jv23\LocalBridge\nexus_local_inference_gateway.py` e il sorgente `f002096` presenti |
| Finestre | PID 9812 e 16124 lasciati aperti |

Il sorgente in memoria del PID 19680 era quello delle 16:04. In quel codice la scadenza di 90 secondi era trattata come annullamento.

## Scambio

Arrestato solo il PID 19680. Avviato il modulo corrente.

| Dato | Valore |
|---|---|
| Nuovo PID | 1504 |
| Porta | 127.0.0.1:8765 |
| Health | `ok=true`, `ollama_reachable=true`, `port=8765` |
| Autenticazione senza token | `UNAUTHORIZED` |
| Streaming | `COMPLETED`, causa `MODEL_DONE` |
| Eventi token | 6 |
| Durata | 45500 ms |
| Identità | la risposta contiene Jarvis |
| Annullamento | no |
| Deadline inviata | 90 |

Il testo della risposta non è stato salvato. Il token non è stato stampato.

Prima dello scambio, il gateway sintetico su `127.0.0.1:8766` ha classificato uno stallo come `TIMEOUT` / `UPSTREAM_STALL` e un annullamento richiesto come `CANCELLED` / `USER_CANCEL`. Quel processo è stato chiuso. La porta 8765 non è stata usata da quella prova.

## Rollback

Non è stato eseguito: health, autenticazione, identità e streaming completato sono riusciti. Se una regressione compare dopo, lo script verificato è `NEXUS_JARVIS_WAVE04/rollback_to_jv24r.ps1`. Riporta la porta al gateway JV-24R, non al processo 19680.

## Finestra

Le due finestre già aperte usano ancora il client precedente. Non sono state chiuse.

Per il collaudo manuale, chiudi quelle finestre e apri:

`C:\Users\User\ClaudeWork\MAX-wave01\JarvisDesktop.vbs`

Il gateway nuovo resta in ascolto mentre la finestra vecchia è aperta. Il client nuovo, dopo il riavvio, mostra `[interrotta]` solo per un annullamento richiesto e `[tempo scaduto: …]` per un timeout.
