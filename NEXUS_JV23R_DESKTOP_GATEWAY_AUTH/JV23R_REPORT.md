# JV-23R — Collegamento della finestra

**Base:** `1da7e8e` nel worktree `C:\Users\User\ClaudeWork\MAX-jv23`.
**Data:** 13 novembre 2026 (Europe/Rome).
**Finestra:** non aperta da questa correzione.

## Causa

Il doppio clic esegue `pyw.exe` sul file `server\jarvis_v1\desktop\__main__.py` del worktree. Quel processo non ha il token né nell’ambiente utente né nell’ambiente di sistema. Il caricamento precedente cercava `C:\Users\User\ClaudeWork\MAX-jv23\LocalBridge\.env`. Quel file non c’è, perché `.env` non è nel repository. La chat si fermava con «Gateway locale non configurato» prima di chiamare `127.0.0.1:8765`.

La prova da riga di comando aveva indicato esplicitamente `C:\Users\User\ClaudeWork\MAX\LocalBridge\.env`. Il doppio clic no. Il file autorizzato è presente. Il suo valore non è stato letto durante questa correzione: lo legge solo il client, in memoria, all’avvio.

L’indicatore «Collegato al computer» usava soltanto `GET /v1/jarvis/health`, che non richiede il token. Poteva quindi comparire anche con la chat non autenticata.

## Correzione

Il client accetta solo due file:

- `LocalBridge\.env` del worktree, se presente e se non c’è un percorso esplicito;
- `C:\Users\User\ClaudeWork\MAX\LocalBridge\.env`.

Un percorso esplicito, passato come argomento dal launcher oppure con `NEXUS_DESKTOP_GATEWAY_ENV`, vince sugli altri. Se non è uno dei due file, non viene aperto. Non c’è risoluzione tramite `.git`. Il token non è nel codice, nel launcher, nei log né in questo rapporto.

L’indicatore ora distingue i due stati. «Chat pronta» compare solo con file accettato, gateway raggiungibile e Ollama raggiungibile. Se il gateway risponde ma la chat non è autenticata, la scritta è «Gateway raggiungibile, chat non autenticata». Se il gateway non risponde, la scritta inizia con «Gateway non raggiungibile» e non dice «Chat pronta».

Gateway, prompt di sistema, Ollama e Windows non sono stati modificati. Il dispatcher non è stato avviato.

## Prove

`test_jv23_desktop_v1.py` e `test_jv23r_gateway_auth.py`: **23 passati**. Le prove nuove usano file temporanei e un token sintetico. Non aprono il file autorizzato.

| Prova | Esito |
|---|---|
| File autorizzato presente | PASS sintetico. Stato `ready`, indicatore «Chat pronta» |
| File assente | PASS sintetico. Nessuna apertura e nessun token caricato |
| File non leggibile | PASS sintetico. Lettura rifiutata, messaggio senza il testo dell’errore |
| Token mancante | PASS sintetico |
| Gateway offline | PASS sintetico. Non viene scritto «Chat pronta» |
| Gateway raggiungibile senza autenticazione | PASS sintetico |
| Nessuna esposizione del token | PASS sintetico. Assente da messaggio, indicatore e `diag.jsonl` |
| Percorso fuori dai due file | PASS sintetico. Il file non viene letto |
| File del worktree senza percorso esplicito | PASS sintetico |

Il doppio clic corretto non è stato eseguito. Resta da osservare sulla finestra riaperta.

## Nuovo doppio clic

1. Chiudi la finestra Jarvis già aperta. Quella copia tiene il codice precedente.
2. In Esplora file apri `C:\Users\User\ClaudeWork\MAX-jv23`, non la cartella `NEXUS_JV23_DESKTOP_V1`.
3. Fai doppio clic su `JarvisDesktop.vbs`.
4. Il launcher passa al client il percorso `C:\Users\User\ClaudeWork\MAX\LocalBridge\.env`. Il client lo carica solo perché è nell’elenco autorizzato.
5. Se gateway e Ollama rispondono, l’indicatore deve dire «Chat pronta». Poi scrivi una frase nella casella e premi Invio.
