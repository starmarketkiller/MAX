# Registro delle 70 attività

Verifica del 13 novembre 2026, Europe/Rome, dopo l'avvio del gateway PID 1504.

| Stato | Conteggio |
|---|---:|
| DONE | 7 |
| PARTIAL | 24 |
| NOT_STARTED | 39 |

`v1_verified` resta **3/10**. Il gateway nuovo ha superato health, autenticazione, identità e uno streaming completato. La finestra in uso dall'utente è ancora il client precedente, quindi il collaudo manuale non è ancora una prova. La percentuale non sale.

Prove nuove, senza cambio di conteggio:

- Il processo 19680 è stato sostituito dal PID 1504. La deadline è rimasta 90 secondi.
- Uno stallo sintetico sulla porta 8766 è `TIMEOUT`, non `CANCELLED`.
- Il ponte documentale è candidato e spento. L'elenco non è concesso.
