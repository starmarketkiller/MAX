# Memoria personale

Livello 1. Riguarda solo ciò che il proprietario conferma di sé. Non contiene il codice di NEXUS e non contiene le corse degli agenti.

Record:

| Campo | Regola |
|---|---|
| `memory_id` | Univoco, opaco |
| `content` | Testo confermato |
| `source` | `DECLARED`, mai `INFERRED` |
| `observed_at` | UTC |
| `verification` | `EMPTY`, `UNKNOWN`, `CONFIRMED`, `REJECTED`, `SUPERSEDED` |
| `sensitivity` | `PERSONAL`. Non scende sotto questo livello |
| `scope` | `OWNER_ONLY` |
| `review_after` | Data, oppure `UNTIL_REPLACED` |
| `correction` | Id del record che sostituisce questo, se c’è |

Rettifica: si aggiunge un record nuovo e il vecchio diventa `SUPERSEDED`. Cancellazione: il contenuto diventa irrecuperabile nel file locale e resta solo l’id e la marca `DELETED`, così l’audit delle condivisioni può dire «non esiste più». Non si riscrivono ledger, test o report di ricerca.

Lo store di conversazione JV esistente non è questo livello. Ha un TTL e campi di task. Può ricordare l’ultimo `task_id` per la sessione. Non può diventare il profilo.
