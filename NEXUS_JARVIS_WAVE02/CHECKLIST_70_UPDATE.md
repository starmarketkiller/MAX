# Registro delle 70 attività

Conteggio invariato: **7 DONE, 24 PARTIAL, 39 NOT_STARTED**.

La prontezza V1 resta **3/10**. Lo streaming misurato sulla porta 8766 non è ancora visibile nella finestra, quindi A04 non diventa DONE.

| ID | Stato | Prova nuova |
|---|---|---|
| A04 | PARTIAL | Primo token a caldo in 286 ms. Senza streaming, 909 ms tutti in fondo. PID 7532 invariato |
| E04 | NOT_STARTED | Piano account contro VM. Nessun account creato |
| F05 | PARTIAL | Handoff fra processi fittizi, dispatcher vero spento |
| F06 | PARTIAL | Duplicato e correlation id osservati fra due processi |
| F07 | PARTIAL | Lock di file sull’adattatore. `TaskQueue` resta single-process |

JV-29, JV-30 e JV-31 non compaiono in questa tabella perché non hanno prove nuove e non sono stati riassegnati.
