# Evidenze

Data: 13 novembre 2026, Europe/Rome. Worktree `C:\Users\User\ClaudeWork\MAX-wave01`.

## Test automatici

`python -m pytest server/tests/test_jv_wave03.py --basetemp C:\Users\User\ClaudeWork\jv23-pytest\wave03c`

9 passed in 8.81s. Coprono la chiusura prima della lettura successiva, il turno parziale, il duplicato ignorato, il pulsante che chiude la richiesta attiva, il client NDJSON che torna `CANCELLED`, il gateway che non legge il resto, il sorgente di TaskQueue invariato, il claim singolo fra due processi, il lease morto in `BLOCKED` e la review respinta.

`python -m pytest server/tests/test_jv23_desktop_v1.py --basetemp C:\Users\User\ClaudeWork\jv23-pytest\wave03d`

12 passed in 1.07s. Il percorso `send` esistente scarta ancora la risposta tardiva quando l'attesa è stata annullata.

`python -m pytest server/tests/test_jv25_chat_path.py server/tests/test_jv26_isolation_policy.py server/tests/test_jv27_desktop_dispatch.py server/tests/test_jv28_agent_protocol.py server/tests/test_jv23r_gateway_auth.py --basetemp C:\Users\User\ClaudeWork\jv23-pytest\wave03b`

24 passed in 2.45s.

`python -m pytest server/tests/test_jv_wave02_multiprocess.py` era incluso nella prima sessione insieme a Wave 03 e al desktop: 25 passed in 10.89s, prima dell'aggiunta del nono test di Wave 03.

## Collaudo sulla porta 8766

Processo temporaneo 20168, poi terminato. Sintesi in `jv34_trial.json`.

- PID 8765 prima e dopo: 7532. Comando invariato.
- Listener Ollama: 8824.
- HTTP 401 senza token.
- Token assente dal log.
- Canale telegram: risposta `ok`, stato COMPLETED.
- Canale desktop in streaming: token visibili e chiusura COMPLETED con `Pronto.`
- Stessa frase desktop senza streaming, a caldo: 1009 ms, JSON completo.
- Client interrotto: marcatore `done: true` assente, `close_s` 0,000171, `client_broken` true.
- Follow-up: 6079 ms. Osservazione registrata: `follow_up_waited`.
- Deadline 0,05 s: HTTP 504, `drained: false`, `upstream_closed: true`, stato CANCELLED, `close_s` 0,000173.
- Dopo la prova la porta 8766 non era in ascolto. Restavano solo connessioni `TIME_WAIT`.
- `activated_8765`: false.

## Lettura JV-35

`jv35_readonly.json` più le appartenenze dei due account sandbox e l'ACE ereditata sulla radice di MAX. Nessun comando di creazione o di `icacls` è stato eseguito.
