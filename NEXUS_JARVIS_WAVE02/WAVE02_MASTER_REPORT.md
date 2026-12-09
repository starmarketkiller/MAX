# Wave 02

**Decisione:** READY_FOR_NEXT_GATE. Nessuna missione passa in produzione.
**Data:** 13 novembre 2026 (Europe/Rome).
**Branch:** `cursor/jv-wave02-1242`, da `c5640d9`, worktree `C:\Users\User\ClaudeWork\MAX-wave01`.
**Prontezza V1:** 3/10. Il registro resta 7 DONE, 24 PARTIAL, 39 NOT_STARTED.

JV-29, JV-30 e JV-31 erano già assegnati nel backlog. Non sono stati riscritti. Il primo ID libero è JV-34. Questa ondata continua JV-25, JV-26, JV-27 e JV-28.

Il gateway sulla porta 8765 è rimasto il PID 7532, health 200 prima e dopo. I processi temporanei 18756 e 17912 e 2872 sono stati chiusi. La porta 8766 è di nuovo libera. Ollama PID 8824 non è stato riconfigurato. Nessun push.

| Missione | Verdetto | Avanzamento |
|---|---|---|
| A — streaming | PASS sul collaudo 8766 | Non caricare il gestore sul PID 7532 senza un sì nuovo |
| B — isolamento Aider | PLAN_READY | Non creare l’account e non avviare Aider |
| C — handoff multiprocesso | PASS sintetico, BLOCKED in produzione | Il dispatcher vero resta spento |

## Cosa sappiamo adesso

Con il prompt desktop e il modello già residente, il primo token è arrivato in **286 ms** e la frase completa in **935 ms**. Senza streaming la stessa frase è arrivata tutta insieme in **909 ms**: il tempo totale è simile, ma l’attesa muta sparisce. La prima chiamata, con il prompt ancora da valutare, ha impiegato **17,1 s** prima del primo token.

Due worker fittizi in processi diversi possono fare claim, report, review e recupero solo perché un lock di file sta nell’adattatore di prova. `TaskQueue` di produzione è ancora single-process. Un account Windows limitato è il primo isolamento reale proponibile; la VM isola di più e costa più RAM. Nessuno dei due è stato creato.
