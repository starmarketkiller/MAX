# Wave 06

13 novembre 2026, Europe/Rome. Nessun push, merge o deploy. Nessun accesso al Vault. Nessun dispatcher, Aider, Render, Control Center o MT5.

## Verdetti

| Ambito | Verdetto |
|---|---|
| Streaming | `USER_ACCEPTANCE_PENDING` |
| Knowledge bridge | `READY_FOR_SOURCE_ALLOWLIST_APPROVAL` |

Lo streaming automatico sul gateway vivo è riuscito: stato `COMPLETED`, causa `MODEL_DONE`, identità Jarvis, autenticazione rifiutata senza token, deadline 90. Manca il collaudo della finestra riavviata. Il ponte è implementato e provato su file sintetici; i documenti reali restano non concessi.

## Processi

| Processo | Prima | Dopo |
|---|---|---|
| Gateway 8765 | PID 19680 | PID 1504 |
| Ollama 11434 | PID 8824 | PID 8824 |
| Finestre desktop | PID 9812 e 16124 | invariate, non chiuse |

Commit di partenza `d18811a`. Branch di questa wave: `cursor/jv-wave06-1242`.

## Prove

Gateway temporaneo e ponte: 23 test passati, inclusi i 12 della wave 05. Il probe vivo ha registrato 6 eventi token in 45500 ms, senza salvare il testo.

## Prossimi tre passi

1. Chiudere le finestre vecchie e aprire `C:\Users\User\ClaudeWork\MAX-wave01\JarvisDesktop.vbs`, poi verificare a mano una risposta completa, un timeout e un annullamento.
2. Decidere se concedere voci dell'elenco, una per una. Senza quel sì il ponte resta spento.
3. Se il collaudo della finestra fallisce, eseguire `NEXUS_JARVIS_WAVE04/rollback_to_jv24r.ps1`.
