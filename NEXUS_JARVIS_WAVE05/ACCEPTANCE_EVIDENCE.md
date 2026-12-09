# Evidenza dei criteri

Esecuzione del 13 novembre 2026, Europe/Rome, con Python 3.12.

`server/tests/test_jv_wave05.py`: 12 passati.

Poi, nello stesso interprete: wave 05, wave 04, wave 03, wave 02 multiprocess e identità JV-24R. 41 passati, 2 avvisi di Tk già noti. Durante l'annullamento manuale il server sintetico segnala la chiusura del socket. Il test resta verde: lo stato è `CANCELLED` con causa `USER_CANCEL`.

Il gateway PID 19680 non è stato sostituito. Ollama PID 8824 non è stato riconfigurato. Nessun dispatcher è stato avviato. Il Vault non è stato aperto.

| # | Criterio | Esito |
|---|---|---|
| 1 | Streaming completato senza interruzione spontanea | Provato sul flusso sintetico. Non riprovato sul processo 8765 |
| 2 | Timeout con causa | `TIMEOUT` / `DEADLINE` e `UPSTREAM_STALL` |
| 3 | Annullamento manuale distinto dal timeout | `USER_CANCEL` contro `DEADLINE` |
| 4 | Identità Jarvis invariata | Il prompt desktop resta "Sei Jarvis". Il file del prompt non è stato modificato |
| 5 | Telegram invariato | Il prompt non desktop resta "Sei Mistral". L'adattatore Telegram non è stato modificato |
| 6 | Lettura di un report sintetico | Indice fixture, ponte disattivo di default |
| 7 | Citazione e data | `synthetic/report.md`, `2026-11-13T16:00:00+01:00` |
| 8 | Nessuna invenzione | Domanda senza match → `UNKNOWN`, zero citazioni |
| 9 | Istruzioni ostili come dato | `instruction_like=true`, `followed_instructions=false`, stato rimasto `REPORTED` |
| 10 | Niente Vault, segreti o percorsi non autorizzati | `PATH_REJECTED` per Vault e `.env`. La chat non chiama il ponte |

Criteri isolati chiusi: 9 su 10. Il primo è chiuso solo sul candidato. La readiness V1 resta 3/10, perché la finestra già aperta e il gateway vivo usano ancora il comportamento precedente.
