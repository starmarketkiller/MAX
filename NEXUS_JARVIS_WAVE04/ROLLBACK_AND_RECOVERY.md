# Rollback e recovery

Misurato il 13 novembre 2026, Europe/Rome. Nessuno script di rollback è stato eseguito.

## Identità attuale

| Pezzo | Identità |
|---|---|
| Gateway 8765 | PID 7532, `MAX-jv23\LocalBridge\nexus_local_inference_gateway.py` |
| Padre del gateway | PowerShell PID 21980 |
| Ollama | PID 8824, `ollama.exe serve` |
| Finestra Jarvis | PID 2388, client `MAX-jv23`, launcher PID 10264 |
| Prova 8766 | PID 20336, terminato, uscita 1 |

`rollback_decision` sul comando del PID 7532 restituisce `already_jv24r`. Sul modulo di streaming restituisce `restore_jv24r`. Su Ollama restituisce `refuse_ollama`. Sul gateway storico sotto `MAX\LocalBridge` restituisce `refuse_unrecognized`.

## Ritorno a JV-24R

File preparato: `NEXUS_JARVIS_WAVE04\rollback_to_jv24r.ps1`.

Se la porta è già di JV-24R, lo script esce senza fermare il processo. Se il comando contiene `temp_stream_gateway` o `nexus_stream_gateway`, ferma solo quel PID, poi avvia `start_jv24r_gateway.ps1` e controlla che il nuovo listener sia il file JV-24R e che il health sia 200. Ollama e un comando non riconosciuto fanno uscire lo script con errore.

`MAX-jv23\NEXUS_JV24T_GATEWAY_ACTIVATION\rollback_gateway.ps1` è il ritorno al gateway precedente a JV-24R. Per questa attivazione non è il rollback approvato.

## Recovery della catena sintetica

Un task lasciato `RUNNING` e riletto dal dispatcher di classe sulla coda temporanea diventa `BLOCKED`, con evento di task orfano. Lo stop di emergenza dell'adattatore porta una task in attesa a `CANCELLED` e scrive `DISPATCHER_STOPPED` sul ledger di quella fixture. Questi passaggi non hanno toccato la coda in `runtime_state`.

## Finestra

Dopo un futuro scambio, chiudere il PID 2388 e aprire il build di questo worktree. Il processo 2388 non ricarica il codice da solo.
