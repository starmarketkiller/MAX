# JV-24T — attivazione del gateway desktop

**Data:** 13 novembre 2026 (Europe/Rome).
**Esito:** PASS. La porta `127.0.0.1:8765` esegue il gateway JV-24R del worktree.
**Commit del codice:** `cfa579e`, presente in `bdddcb6`.

# Controlli prima dell’arresto

| Controllo | Esito |
|---|---|
| Processo iniziale | PID 1504, `C:\Users\User\ClaudeWork\MAX\LocalBridge\nexus_local_inference_gateway.py` |
| Avvio originale | PowerShell PID 1384, `start_gateway.ps1`, senza ciclo di riavvio |
| Task «NEXUS Local Inference» | Assente |
| Avvio automatico | Solo `Ollama.lnk`. Non è stato aggiunto nulla |
| Tunnel Cloudflare | Nessun processo |
| Client TCP sulla 8765 | Nessuno |
| Finestra Jarvis | PID 20992, già aperta. Una richiesta in corso non c’era |
| Ollama | PID 8824 |
| Configurazione | File autorizzato presente. Nessun valore stampato e nessun file modificato |
| Rollback | Con il gateway originale in ascolto esce senza fermarlo |

Il primo avvio del nuovo processo si è chiuso subito, prima di rispondere all’health. Il rollback ha ripristinato il file originale: health 200, PID 21424. Il launcher è stato corretto e l’attivazione è stata ripetuta una volta.

# PID

| Momento | PID | Percorso |
|---|---|---|
| Osservato all’inizio | 1504 | Gateway del checkout principale |
| Dopo il rollback intermedio | 21424 | Stesso file originale |
| Gateway attivo ora | 7532 | `C:\Users\User\ClaudeWork\MAX-jv23\LocalBridge\nexus_local_inference_gateway.py` |
| Launcher del gateway attivo | 21980 | `start_jv24r_gateway.ps1` |
| Ollama, prima e dopo | 8824 | Invariato |
| Finestra Jarvis, prima e dopo | 20992 | Invariata |

# Health e regressioni

Health: HTTP 200, `{"ok": true, "ollama_reachable": true}`.

| Prova | Tempo | Esito |
|---|---|---|
| Chat senza token | — | 401 |
| Senza `channel` | 9 032 ms | Si presenta come assistente di Mistral AI |
| `channel=desktop` | 17 625 ms | «Sono Jarvis. Il motore locale che scrive le frasi è ministral-3:3b.» |

Il riscaldamento ha impiegato 3,79 s. Il log contiene solo l’ascolto sulla porta 8765 e l’esito del riscaldamento. Render, il dispatcher, gli agenti, il trading e i servizi di sistema non sono stati toccati. Non c’è stato push.

Dopo un riavvio di Windows questo processo non riparte da solo: il task di logon non esiste e non è stato creato.

# Rollback

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File C:\Users\User\ClaudeWork\MAX-jv23\NEXUS_JV24T_GATEWAY_ACTIVATION\rollback_gateway.ps1
```

Ferma solo un listener il cui comando è il gateway del worktree, poi avvia `C:\Users\User\ClaudeWork\MAX\LocalBridge\start_gateway.ps1`. Non stampa la configurazione e non modifica `.env`. Se sulla porta c’è già il gateway originale, non lo ferma.

# Collaudo manuale della finestra

La finestra già aperta parla con questa porta. Non va chiusa.

1. Nella scheda Conversazione scrivere: `Come ti chiami, in una frase?`
2. La risposta attesa contiene Jarvis e `ministral-3:3b`.
3. Poi scrivere: `Qual è lo stato della coda NEXUS?`
4. La risposta attesa inizia con `UNKNOWN`.

Se compare un errore di collegamento, attendere qualche secondo e inviare di nuovo la stessa domanda. Il rollback qui sopra riporta il gateway precedente.
