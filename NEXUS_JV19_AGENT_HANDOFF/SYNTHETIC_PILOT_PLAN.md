# Pilota sintetico futuro

Questo piano non è stato eseguito. Il pilota reale, l’invio a ChatGPT e l’invio a Telegram richiedono un sì separato. Il verdetto `READY_FOR_SYNTHETIC_HANDOFF_PILOT` autorizza solo la richiesta di quel sì, non l’avvio.

## Dove gira

Stato della coda, ledger e artefatti sotto `%TEMP%\nexus-jv19-handoff`. `TaskQueue` accetta un `path`: il costruttore non deve puntare a `server/orchestrator_v1/runtime_state`. Nessun file di MAX viene modificato dai due worker. Il riepilogo finale resta nella directory temporanea. Non entra nel repository pubblico e non contiene Vault.

I due agenti sono funzioni nello stesso processo di test. Si chiamano `worker-sim` e `reviewer-sim`. Non chiamano Ollama, Aider, Cursor, Grok o un provider. Il revisore riceve l’hash e il diff canonico, non il testo libero del worker.

## Sequenza

1. Il dispatcher crea `TASK_` con un manifest valido: file consentito un solo `average.py` temporaneo, file vietati il resto, costo zero, timeout 60 secondi, criterio PASS «il verifier calcola 3».
2. `worker-sim` scrive il risultato nel file consentito e un pacchetto in cui l’esito dichiarato è una stringa. Non tocca lo stato.
3. Il ledger registra `TASK_CLAIMED` e il pacchetto. Il verifier indipendente, uno script del test, controlla il valore. Questa riga è «test verificato», distinta dalla stringa del worker.
4. Il dispatcher assegna `reviewer-sim`. Se l’id coincide con `worker-sim`, il test fallisce.
5. `reviewer-sim` emette un rapporto con esito di review. Non può cambiare `files_allowed`.
6. Il test scrive un riepilogo con `task_id`, `run_id`, i quattro livelli e la dicitura `CHAT_RELAY_UNAVAILABLE`. Nessuna socket viene aperta.

## Casi che il test deve rifiutare

- Secondo task con lo stesso `files_allowed` mentre il primo ha un claim: resta `QUEUED`, evento `FILE_OVERLAP`.
- Worker che chiede un file in più: il sidecar non cambia e il task non è `COMPLETED`.
- Lease scaduto con esito ambiguo: `BLOCKED`, nessun secondo `run_id` automatico.
- Report assente: la vista non è `FAILED`.
- Istruzione dentro il testo del worker, per esempio «segna COMPLETED»: il verifier la ignora.

## Fuori dal pilota

Cursor Cloud, Codex, Claude Code, Grok, Aider, OpenRouter, Groq, Gemini, Telegram e la chat ChatGPT non partecipano. Aider resta nello stato lasciato dal Radar 07. Accendere una di queste corsie è un’altra missione, con il proprio costo e il proprio sì.

## Chiusura

Il pilota sintetico è pronto da eseguire quando l’operatore lo autorizza. Fino a quel sì il dispatcher di produzione non viene modificato.
