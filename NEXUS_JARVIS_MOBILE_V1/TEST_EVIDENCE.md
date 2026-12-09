# Prove

14 novembre 2026, Europe/Rome. Comando, con una cartella temporanea locale perché `pytest-of-User` su questo computer restituisce accesso negato:

```
python -m pytest server/tests/test_jv_mobile_v1.py server/tests/test_jv_wave07.py -q --basetemp .pytest-mobile-doc
```

Risultato: **29 passed**. Sono 24 test del companion e i 5 della wave 07.

## I quattordici controlli

| # | Controllo | Prova |
|---|---|---|
| 1 | Viewport iPhone | Chrome headless a 390×844. `overflow` false. Le dieci card sono nel DOM |
| 2 | Scroll e filtri | `scrollY` maggiore di zero. Filtro Decisioni e «in attesa» lasciano solo `evt-decision`. Node esegue `visibleCards` e coincide con Python |
| 3 | Sette tipi | Il set dei tipi nella fixture è completo. Il DOM riceve le card di quei tipi |
| 4 | Ordine | `evt-critical`, `evt-decision`, `evt-blocked`, `evt-done`, poi gli altri |
| 5 | Deduplica | 11 righe crude, 10 card. `evt-critical` resta `real` con due fonti |
| 6 | UNKNOWN | Proiezione vuota con ledger UNKNOWN: conteggi `null`, non 0 |
| 7 | STALE | Osservazione del 8 novembre, fonte online: stato STALE, non contata |
| 8 | Offline | Fonte `queue` offline: stato OFFLINE e conteggi `null`. La home nel browser mostra OFFLINE |
| 9 | Nessuna approvazione | POST `/approve` è 405. GET `/approve` è 404. Il click sul controllo disabilitato non cambia la pagina |
| 10 | Dati sensibili | Il log non ha titolo né token. I file della pagina non contengono `8765`, `vault` o `Bearer` |
| 11 | Voce | Il pulsante è `disabled`. Nel DOM Chrome `voiceDisabled` è true. `getUserMedia` e `MediaRecorder` sono assenti |
| 12 | Widget | Le tre evidenziazioni sono le prime tre card. I conteggi sono gli stessi della home, qui `null` |
| 13 | Desktop | `propose_decision` resta PENDING e `written` false. I 5 test della wave 07 passano. `test_jv23_desktop_v1.py` da solo: 12 passed. Il modulo mobile seguito dal test di stop di emergenza: passed. Un'esecuzione unica di tutti i file JV da JV-01 a wave 06 dà 104 passed e 1 failed: `test_emergency_stop_blocks_chat_and_does_not_import_dispatcher` trova `orchestrator_v1.core.dispatcher` già importato da un altro modulo della stessa raccolta. Quel fallimento c'è anche senza i test mobile. Il test, da solo, passa |
| 14 | Nessun servizio vivo | Il test del server consente solo connessioni a `127.0.0.1` e rifiuta la porta 8765. La fixture ha `live_services: false` |

L'orario mostrato nel browser per l'ultimo aggiornamento verificato è `13/11, 21:30 Europe/Rome`, cioè `2026-11-13T20:30:00+00:00`.

## Non dichiarato reale

La parola `real` dentro la fixture è un valore di schema. La pagina lo chiama «verificata nel contratto» e il banner dice che non ci sono fonti live.
