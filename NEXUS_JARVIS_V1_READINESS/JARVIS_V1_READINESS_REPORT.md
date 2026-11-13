# Jarvis V1 — prontezza operativa

**Osservazione:** 13 novembre 2026 (Europe/Rome), branch `cursor/jv22-personal-os-1242`.
**Metodo:** codice del checkout, test presenti, una chat locale, controlli di processo sul PC. Nessun invio esterno. Il Vault non è stato aperto. Trading e MT5 non sono stati toccati.

# NEEDS_INTEGRATION

Prontezza end-to-end: **1/10 = 10%**.

Il criterio è unico e pubblicato: un requisito vale 1 solo se, in questo audit, esiste una prova riproducibile senza mock che un utente possa ripetere. Gli altri nove restano 0. Non si sommano codice e test unitari dentro questa percentuale.

| # | Requisito | Prova di questo audit | Punteggio |
|---|---|---|---|
| 1 | Chat testuale naturale e stabile | 13 novembre 2026, 01:33:21 (Europe/Rome). `local_chat_cli.run_turn` verso `127.0.0.1:8765`, prompt di 33 caratteri, risposta `PONG`, `ok=true`, 56 359 ms. Diagnostica in `%TEMP%`, senza testo nel log | 1 |
| 2 | Finestra desktop | Nessun eseguibile di finestra. Esiste solo il piano `docs/NEXUS_OPERATIONAL_CORE_DESKTOP_PLAN_V1.md` | 0 |
| 3 | Avvio automatico e recupero | Nella cartella Esecuzione automatica di Windows c’è `Ollama.lnk`. Non c’è un avvio di Jarvis. Il recupero orfani è codice e test, non una prova di crash della finestra | 0 |
| 4 | Voce in ingresso e uscita | Nessun modulo voce in `server/jarvis_v1` | 0 |
| 5 | Stato NEXUS | `task_queue_v1.json` assente. La porta 8765 risponde. Non è stata fatta una domanda di stato attraverso la chat | 0 |
| 6 | Memoria operativa persistente | `ConversationStore` esiste. Non è stato riaperto dopo un reboot in questo audit | 0 |
| 7 | Promemoria e notifiche | Nessun promemoria creato. Telegram non è stato chiamato | 0 |
| 8 | Dispatcher agenti | Il dispatcher di produzione non è stato avviato. JV-20 ha usato la libreria solo sotto `%TEMP%` | 0 |
| 9 | Raccolta rapporti | Nessun relay. `CHAT_RELAY_UNAVAILABLE` resta il giudizio di JV-19, confermato da JV-20 | 0 |
| 10 | Sicurezza, recovery e collaudo dei dieci requisiti | Non esiste un percorso unico che li attraversi | 0 |

La chat delle 01:33 è passata dal CLI Python, non da una finestra. Il primo token ha impiegato circa 56 secondi: il canale risponde, e non è ancora un avvio da scrivania.

## Cosa non va rifatto

Gateway di inferenza, `JarvisGateway` di schema, coda, ledger, dispatcher, ponte locale, `ConversationStore`, `NotificationEngine`, awareness JV-08, handoff degli artefatti, policy premium e il piano Radar 03. I dettagli sono in `FEATURE_MATRIX.md`.

## Decisioni

Serve una shell desktop che chiami il CLI e il gateway già misurati. Voce, promemoria e autostart di Jarvis non hanno un componente da collegare: sono assenti. Gli agenti esterni restano non integrati.

## Prossimi tre passi

1. Avvolgere `local_chat_cli` in una finestra locale, senza un secondo gateway.
2. Non avviare Jarvis con Windows finché quella finestra non dimostra il recupero dopo un kill del processo.
3. Lasciare spenti Telegram, ChatGPT e gli agenti esterni.
