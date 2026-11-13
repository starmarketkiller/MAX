# Wave 03

Data della misura: 13 novembre 2026, Europe/Rome. Base: commit `830ff22` sul branch `cursor/jv-wave02-1242`, worktree `C:\Users\User\ClaudeWork\MAX-wave01`. Lavoro nuovo sul branch `cursor/jv-wave03-1242`.

Il gateway attivo è rimasto il PID 7532, comando `C:\Users\User\ClaudeWork\MAX-jv23\LocalBridge\nexus_local_inference_gateway.py`, in ascolto su `127.0.0.1:8765`. Ollama è rimasto il PID 8824. La porta 8766 è stata usata solo dal processo temporaneo 20168, poi chiuso. Il suo codice di uscita 1 è l'effetto della chiusura, non un crash durante la risposta.

Prontezza V1: **3/10**. Registro: **7 DONE / 24 PARTIAL / 39 NOT_STARTED**. Nessun criterio end-to-end nuovo è stato dimostrato sulla finestra che il proprietario sta usando.

## Esito per missione

| Missione | Esito | Fatto |
|---|---|---|
| JV-34 | Candidato provato su 8766 | Token progressivi, canali desktop e telegram, 401, chiusura del socket, stato CANCELLED. Il follow-up ha atteso 6079 ms: il campionamento di Ollama non è dimostrato fermo. Il PID 7532 non è stato sostituito |
| JV-35 | Lettura completata | Account limitato, VM e gruppo sandbox confrontati. Nessun account creato e nessuna ACL cambiata. Il gruppo già presente può leggere MAX |
| JV-36 | Candidato su fixture | Due processi, un solo claim. Lease morto in BLOCKED. Review respinta non promossa. `task_queue.py` invariato |
| JV-37 | Prontezza, worker spento | Aider non è sul PATH di questo interprete. Senza il confine di JV-35 il worker reale resta chiuso |

## Confronto con Wave 02

Wave 02 aveva mostrato il trasporto streaming e, insieme, che un timeout o un client chiuso venivano comunque letti fino in fondo. Wave 03 chiude il socket upstream e risponde `drained: false` con stato `CANCELLED`. La finestra sulla porta 8765 continua a ricevere la risposta intera. La percentuale resta 3/10 perché il proprietario non vede ancora i token nella finestra in uso.

## Verdetto

**NEEDS_USER_AUTHORIZATION**

Il candidato è pronto per un gate di attivazione. L'attivazione sulla porta 8765, la creazione dell'account e il worker reale non fanno parte di questa autorizzazione.

## Prossimi tre passi

1. Decidere se sostituire il PID 7532 con il candidato di `MAX-wave01`, usando la procedura e il rollback scritti in `APPROVAL_GATES.md`. Fino a quel sì il processo 7532 resta com'è.
2. Decidere se creare un account Windows nuovo, diverso da `CodexSandboxUsers`, e applicare le ACL di negazione su MAX, sui worktree e sul Vault. Fino a quel sì il pilota Aider non si crea.
3. Dopo il confine, eseguire i test negativi e solo allora una task sintetica dentro la directory pilota. JV-36 resta fuori dalla TaskQueue di produzione finché non esiste un gate dedicato.
