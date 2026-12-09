# Programma Jarvis V1

**Verdetto:** NEEDS_AUTHORIZATION
**Baseline verificata:** worktree `C:\Users\User\ClaudeWork\MAX-jv23`, commit `cfa579e`, 13 novembre 2026 (Europe/Rome).
**Prontezza V1:** 3/10 = 30%.

Questo programma registra il backlog. Non avvia servizi, non applica patch al checkout principale e non esegue il collaudo JV-24S.

## Completate nel worktree

JV-23 ha la finestra desktop, collaudata dal proprietario con il doppio clic. JV-23R ha corretto l'autenticazione del client. JV-24R, commit `cfa579e`, separa il prompt desktop da quello Telegram. I test sintetici di quella patch sono passati. Le risposte misurate sono state ottenute chiamando il codice nuovo verso Ollama, non attraverso il processo sulla porta 8765.

## Solo progettate

JV-19, JV-21 e JV-22. JV-24S è la procedura di collaudo e non è stata eseguita. JV-25, JV-26, JV-27, JV-28, JV-29, JV-30, JV-31, JV-32 e JV-33 sono nel backlog, senza codice nuovo in questo giro.

## Patch pronta ma non caricata dal processo vivo

`cfa579e` è nel worktree. Il processo PID 1504 carica ancora `C:\Users\User\ClaudeWork\MAX\LocalBridge\nexus_local_inference_gateway.py`. Il backend Render non riceve i commit locali.

## Prove

Reali, fatte dal proprietario: apertura della finestra, «Chat pronta», autenticazione e conversazione. Quella conversazione si presentava ancora come Mistral, perché il processo vivo non ha il prompt desktop.

Sintetiche: JV-20 11/11 nel pilota temporaneo; Radar 07 con tre prove e nessuna promozione; JV-24R con 61 test più 12 di autenticazione. Grok Linux 03 e 04 non sono in questo worktree: i PASS dichiarati dall'utente non sono stati riletti qui. La review indipendente di Grok resta aperta.

## Integrazioni mancanti

Dispatcher produttivo, worker reale, voce, avvio automatico, notifiche Windows, iPhone, provider cloud, memoria confermata. Le quattro categorie del profilo sono `UNKNOWN`. Nessun agente esterno è collegato a Jarvis. Il costo osservato delle prove locali è zero: non è stata letta alcuna fattura e non è stato attivato alcun provider.

## Autorizzazioni ancora necessarie

Eseguire la procedura JV-24S. Riavviare il gateway solo dopo quel PASS, con un sì separato. Ogni task da JV-25 a JV-33 richiede il proprio sì prima del codice, salvo i rapporti già scritti.

## Prossime tre azioni

1. Autorizzare il collaudo JV-24S sulla porta 8766, senza chiudere il PID 1504.
2. Non avviare JV-25 con un benchmark che scarichi modelli o sposti il modello residente.
3. Tenere JV-27 fermo finché il collaudo desktop e il piano JV-26 non hanno un esito.
