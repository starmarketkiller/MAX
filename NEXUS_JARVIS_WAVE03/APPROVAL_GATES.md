# Gate di approvazione

Questi passi descrivono l'attivazione. Wave 03 non li ha eseguiti sulla porta 8765.

## JV-34 — attivazione del gateway, in attesa di un sì

Condizioni già vere nel collaudo su 8766:

- i test automatici elencati in `TEST_EVIDENCE.md` sono PASS;
- il canale assente resta telegram e il canale `desktop` resta desktop;
- senza token la risposta è 401;
- il log non contiene il token;
- una risposta interrotta è `CANCELLED` e `drained: false`;
- una risposta non streaming torna il JSON completo.

Identità osservata il 13 novembre 2026, Europe/Rome:

- porta 8765, PID 7532, interprete Python 3.12, script `C:\Users\User\ClaudeWork\MAX-jv23\LocalBridge\nexus_local_inference_gateway.py`;
- Ollama, PID 8824, `C:\Users\User\AppData\Local\Programs\Ollama\ollama.exe`;
- prova 8766, PID 20168, modulo `jarvis_v1.performance.temp_stream_gateway`, terminato, uscita 1.

Procedura, da eseguire solo dopo un sì esplicito:

1. Rileggere il PID in ascolto su 8765 e il suo comando. Se non è più 7532, fermarsi.
2. Fermare solo quel processo Python. Non fermare il PID 8824.
3. Avviare il gateway del worktree autorizzato sulla porta 8765 con il token già usato dal launcher esistente. Il token non si stampa e il file `.env` non si modifica.
4. Controllare `GET /v1/jarvis/health` e una chat desktop breve.
5. Aprire la finestra del build che contiene `send_stream`. Impostare `JARVIS_STREAM_GATEWAY=8766` solo per un collaudo contro la porta temporanea. Contro la 8765 la variabile resta assente finché quel processo non parla NDJSON.

Rollback della prova 8766, già usato per il PID 20168: terminare il processo solo se il comando contiene `temp_stream_gateway` e il PID non è 7532 né 8824.

Rollback della futura sostituzione sulla 8765: lo script già presente `C:\Users\User\ClaudeWork\MAX-jv23\NEXUS_JV24T_GATEWAY_ACTIVATION\rollback_gateway.ps1`. Non è stato eseguito in questa wave. Rifiuta di fermare Ollama e un listener che non riconosce.

Collaudo desktop, dopo l'attivazione autorizzata:

1. Inviare una frase breve e vedere i token comparire prima della frase intera.
2. Premere interrompi durante un elenco lungo. La riga deve restare `[interrotta]`, con stato CANCELLED, e un completamento tardivo dello stesso id non deve aggiungere una seconda risposta.
3. Chiedere il nome: la finestra desktop resta Jarvis. Un cliente senza canale resta sul prompt telegram.

## JV-35

Il sì necessario è la creazione di `nexus-aider-worker` e l'applicazione della matrice in `JV35_AIDER_ISOLATION.md`. Il gruppo `CodexSandboxUsers` non va riusato.

## JV-36

Il sì necessario, separato, è l'innesto del candidato nella coda usata dal dispatcher. Fino ad allora il sidecar resta sulle fixture.

## JV-37

Il worker reale resta chiuso finché i test negativi di JV-35 non sono stati eseguiti e conservati. Nessun provider esterno entra senza un sì dedicato.
