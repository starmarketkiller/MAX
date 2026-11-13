# JV-37 — Prontezza del primo agente

Il collegamento desiderato è Jarvis, dispatcher, worker, reviewer, ledger, report, Jarvis. In questa wave il tratto eseguibile resta quello sintetico già presente: l'adattatore desktop, il protocollo e il candidato JV-36. Il dispatcher di produzione non è stato avviato.

## Worker candidato

Aider è il candidato locale indicato dal radar precedente. Su questa macchina, il 13 novembre 2026, `where.exe aider` non trova un eseguibile e `import aider` nell'interprete del gateway non trova il modulo. Non è stato fatto un inventario dell'intero disco. Non c'è quindi un binario verificato da collegare.

Anche se il binario venisse indicato, JV-35 non ha un confine che gli impedisca di leggere MAX. Il gruppo `CodexSandboxUsers` ha già lettura ereditata sulla radice del repository. Per questo nessun worker reale è stato acceso e nessuna task è stata eseguita sul repository MAX.

Grok, Codex, Claude e gli altri servizi esterni non sono stati collegati.

## Contratto pronto per quando il confine esisterà

1. L'utente approva in modo esplicito. `approve(explicit=False)` resta in attesa. La chat non allarga le capability.
2. La sola capability ammessa nel pilota è `synthetic_noop`, su file dentro `C:\Users\User\ClaudeWork\jv35-aider-pilot`.
3. Budget del primo collaudo: una task, timeout del lease scritto nel sidecar, nessun retry automatico verso un modello esterno.
4. Il report entra nel ledger solo con il digest del payload. Un report senza il lease valido non viene promosso.
5. Una review respinta lascia `ESCALATION_REQUIRED`.
6. Lo stop chiude il socket del candidato streaming, cancella i task aperti dell'adattatore e, quando l'account esisterà, termina i processi di quell'utente.
7. Il collaudo di integrazione, non eseguito, sarà: una fixture sintetica, un worker nel pilota, un reviewer che rifiuta una volta e ne accetta un'altra, e la stessa riga visibile a Jarvis come stato del ledger. Fino ai test negativi di JV-35 questo collaudo resta chiuso.
