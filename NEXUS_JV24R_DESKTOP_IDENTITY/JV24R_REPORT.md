# JV-24R — Identità desktop

**Base verificata:** `9e3fb78` nel worktree `C:\Users\User\ClaudeWork\MAX-jv23`.
**Data:** 13 novembre 2026 (Europe/Rome).
**Finestra:** non aperta. Il processo sulla porta 8765 non è stato riavviato.

# READY_FOR_USER_ACCEPTANCE

Prontezza V1: **3/10 = 30%**. Questa missione non aggiunge un punto: i dieci criteri restano quelli già contati. L’identità è una qualità della chat, non un undicesimo requisito.

## Causa

`POST /v1/jarvis/chat` usava per ogni chiamata il prompt Telegram «Sei Mistral» e chiudeva con `Mistral:`. La finestra passava da quella stessa route. Un contesto aggiunto al messaggio dell’utente non cambiava l’istruzione iniziale.

## Correzione

Il gateway sceglie il prompt solo con il valore esatto `channel == desktop`. Se il campo manca, o ha un altro valore, resta il prompt Telegram. I campi `system`, `prompt` e `profile` non vengono letti. Il canale non chiama i permessi e non autorizza azioni.

Nel canale desktop il nome è Jarvis e il motore dichiarato è `ministral-3:3b`. Preferenze, obiettivi, strumenti e progetti restano `UNKNOWN`. Le funzioni pronte, sperimentali e non operative sono scritte nel prompt fisso.

Il modello da 3B non tiene stabile il nome né lo stato. Due risposte della finestra sono quindi corrette dal programma, dopo la generazione:

- a «come ti chiami», «chi sei» o «come ti presenti», se la frase del modello non contiene Jarvis, la finestra mostra «Sono Jarvis. Il motore locale che scrive le frasi è ministral-3:3b.»;
- a una domanda di stato su coda, queue o NEXUS, senza un blocco dati del programma, la finestra mostra `UNKNOWN` e dice che uno stato mancante non è una missione fallita né un risultato negativo.

`server/jarvis_v1/service.py` non è stato modificato. Il prompt Telegram del gateway è lo stesso testo di prima.

## Prove

Ultima esecuzione: 61 test di identità, finestra, gateway e client, più 12 test di autenticazione. Tutti passati. I dettagli sono in `PROMPT_SEPARATION_TESTS.md` e `DESKTOP_RESPONSE_RESULTS.md`.

## Limite operativo

Il processo in ascolto è ancora il gateway del checkout principale:

`C:\Users\User\ClaudeWork\MAX\LocalBridge\nexus_local_inference_gateway.py`, PID 1504.

Le misure di questa missione hanno chiamato il codice nuovo nello stesso processo di misura, verso Ollama locale. Il doppio clic attuale parla invece con il processo vecchio e quindi riceve ancora Mistral.

## Prossimi tre passi

1. Fermare il gateway del checkout principale e avviare quello del worktree, con un’autorizzazione separata. Non è stato fatto qui.
2. Chiudere la finestra già aperta e fare doppio clic su `C:\Users\User\ClaudeWork\MAX-jv23\JarvisDesktop.vbs`. Chiedere «Come ti chiami, in una frase?».
3. Lasciare le quattro categorie `UNKNOWN` finché non vengono salvate a mano.
