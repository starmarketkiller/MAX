# Registro delle 70 attività

Verifica del 13 novembre 2026, Europe/Rome, dopo l'aggiornamento delle sole evidenze.

| Stato | Conteggio |
|---|---:|
| DONE | 7 |
| PARTIAL | 24 |
| NOT_STARTED | 39 |

`v1_verified` resta **3/10**. Una prova sulla porta 8766 e una coda su fixture non sono un criterio end-to-end sulla finestra in uso.

Righe toccate solo nel testo di evidenza:

- A04 resta PARTIAL. I token sono visibili sul candidato 8766. La finestra collegata al PID 7532 non li mostra. Il follow-up da 6079 ms non dimostra l'arresto del campionamento.
- E04 resta NOT_STARTED. La lettura di account, hypervisor e ACL è registrata. L'account pilota non esiste e le ACL non sono cambiate.
- F05 e F07 restano PARTIAL. Il claim fra processi, il lease scaduto e la review respinta sono provati nel candidato. La TaskQueue di produzione è invariata.

JV-29, JV-30 e JV-31 non sono stati riassegnati. Il primo identificativo libero dopo questa wave è JV-38.
