# Priorità e deduplica

La funzione è `band` in `jarvis_v1.mobile.feed`. A parità di banda vince l'evento più recente, usando `occurred_at`.

| Banda | Condizione |
|---|---|
| 0 | Evidenza `real` e severità critical |
| 1 | Decisione `real` che richiede il proprietario |
| 2 | Task `real` in BLOCKED o ESCALATION_REQUIRED |
| 3 | Completamento con evidenza `real` |
| 4 | Critico non verificato |
| 5 | Decisione non verificata che richiede il proprietario |
| 6 | Blocco non verificato |
| 7 | COMPLETED senza prova verificata, inclusa la sola dichiarazione di un agente |
| 8 | Aggiornamento ordinario |
| 9 | Opportunità |

La inbox e il filtro «Solo prioritari» tengono le bande 0–6.

## Deduplica

La chiave è `event_id`. Di due osservazioni si tiene l'evidenza più forte, nell'ordine `real`, `partial`, `synthetic`, `unverified`. `occurred_at` resta il più antico. `observed_at` resta il più recente. `source_ids` unisce le fonti. Un evento già proiettato e passato come `retained` sopravvive anche se il nuovo lotto non lo contiene: una riconnessione non cancella una card assente dal messaggio appena arrivato.

La fixture manda due volte `evt-critical`. Resta una card `real`, con fonti `desktop` e `reports`.
