# Wave 04

Data: 13 novembre 2026, Europe/Rome. Base verificata: commit `49bf061` sul branch `cursor/jv-wave03-1242`, worktree `C:\Users\User\ClaudeWork\MAX-wave01`. JV-38, JV-39 e JV-40 non comparivano nel backlog. Il lavoro nuovo è sul branch `cursor/jv-wave04-1242`.

Gateway in ascolto: PID 7532, comando `C:\Users\User\ClaudeWork\MAX-jv23\LocalBridge\nexus_local_inference_gateway.py`, porta `127.0.0.1:8765`, health 200. Processo padre: PowerShell PID 21980, ancora in attesa. Ollama: PID 8824, `ollama.exe serve`, porta `127.0.0.1:11434`. Nessuna connessione TCP stabilita verso la 8765 al momento del controllo. La finestra aperta è il PID 2388 (`pythonw`, build `MAX-jv23`) lanciato dal PID 10264. Non è stata chiusa.

Prontezza V1: **3/10**. Registro: **7 DONE / 24 PARTIAL / 39 NOT_STARTED**.

## Missioni

| Missione | Test eseguiti | Non eseguiti | Patch | Autorizzazione |
|---|---|---|---|---|
| JV-38 | Route desktop, 401, identità Jarvis, Telegram, streaming, interruzione, rollback classificato | Sostituzione del PID 7532, collaudo sulla finestra aperta | Desktop sulla route streaming; la porta 8765 resta chiusa senza flag | Sì esplicito prima dello scambio |
| JV-39 | ACL in lettura, policy sintetica su directory temporanea | Account, ACL, directory pilota, test sotto l'identità futura | Nessuna modifica Windows | Sì dedicato per account e ACL |
| JV-40 | Catena sintetica con la classe dispatcher, claim fra processi, review, recovery, stop | Dispatcher di produzione, Aider, coda reale | Modulo sulla coda temporanea. `task_queue.py` invariato | Il confine JV-39 prima di un worker reale |

## Verdetto

**NEEDS_USER_AUTHORIZATION**

Il pacchetto di JV-38 è nello stato **READY_FOR_STREAMING_ACTIVATION**. Lo scambio sulla porta 8765 non è stato fatto. Il follow-up dopo l'interruzione ha impiegato 6046 ms: il campionamento di Ollama non è dimostrato fermo.

## Prossimi tre passi

1. Approvare lo scambio del solo PID 7532 con la procedura di `JV38_STREAMING_ACTIVATION_GATE.md`, oppure lasciarlo com'è.
2. Approvare la creazione di `nexus-aider-worker`, fuori da `CodexSandboxUsers`, e la matrice di `JV39_AIDER_SECURITY_PLAN.md`.
3. Dopo i rifiuti misurati sotto quell'account, rieseguire la catena di JV-40 nel solo albero pilota.
