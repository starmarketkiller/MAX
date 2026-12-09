# Wave 01

**Verdetto:** READY_FOR_NEXT_GATE.
**Data:** 13 novembre 2026 (Europe/Rome).
**Branch:** `cursor/jv-wave01-1242`, da `dbb5373` nel worktree `C:\Users\User\ClaudeWork\MAX-wave01`.
**Prontezza V1:** 3/10. Non è aumentata.

Il gateway in ascolto è rimasto il PID 7532, file `C:\Users\User\ClaudeWork\MAX-jv23\LocalBridge\nexus_local_inference_gateway.py`. Health 200. Nessun push.

## Ricognizione

Il checkout `MAX` è su `cursor/jv22-personal-os-1242`, commit `c34ac0c`, con file non tracciati che non sono stati toccati. Il desktop verificato è `MAX-jv23` a `dbb5373`, sopra `cc85866` e `cfa579e`. Dopo quei commit, nel worktree vivo, non c'erano modifiche ulteriori: `dbb5373` è l'attivazione del gateway.

Il backlog in `NEXUS_JARVIS_MASTER_PROGRAM_V1` segnava JV-25, JV-26, JV-27 e JV-28 come non iniziate, in attesa del collaudo d'identità. Quel collaudo è chiuso dal proprietario. I componenti riusati sono la coda, il ledger, il dispatcher esistente lasciato spento, il gate dei permessi desktop e i rapporti AR05, AR07, JV-19 e JV-20. Non è stato aggiunto un secondo orchestratore.

## Risposte

1. Jarvis diventa sensibilmente più veloce solo accorciando la generazione. Il prompt e la richiesta HTTP pesano meno di un millisecondo. La via proposta è lo streaming del primo token, in una patch non attivata, così l'attesa visibile non resta muta per 9–18 secondi. Non accelera il modello.
2. Un agente locale richiede un account Windows limitato o una VM. Il virtualenv non isola. La policy nuova rifiuta Vault, home, repository reale, segreti, rete e figli non autorizzati, e distingue una patch proposta da una autorizzata.
3. Jarvis crea una richiesta nella coda esistente. Resta in attesa finché il sì non è esplicito. Un worker fittizio la prende con un claim, scrive il report nel ledger e non può allargare i permessi.
4. I messaggi portano task, esecuzione, mittente verificato, destinatario, permessi, baseline, digest, stato, correlation id e versione. Duplicati, ritardi, cadute, review respinte, report mancanti, riavvii e conflitti restano tracciati. Due worker non approvano da soli.
5. Sul PC reale, la funzione già collaudata è la conversazione nella finestra aperta. La prima funzione nuova da collaudare è lo streaming su `127.0.0.1:8766`, non sulla 8765. Aider e il dispatcher vero vengono dopo, con sì separati.

## Missioni

| Missione | Stato | Test eseguiti | Solo proposti |
|---|---|---|---|
| JV-25 | PARTIAL | 4, più il benchmark sintetico | Stream reale su 8766, confronto modelli |
| JV-26 | PARTIAL | 2 | Account limitato e una prova Aider sulla copia |
| JV-27 | PARTIAL | 4 | Dispatcher acceso e worker non fittizio |
| JV-28 | PARTIAL | 2 | Processi separati e revisore indipendente |

Dettaglio, rischi e tre azioni successive sono nei rapporti di ogni missione. Il registro delle 70 attività è aggiornato solo sulle otto righe con prove nuove.
