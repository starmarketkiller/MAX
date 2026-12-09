# Audit della validazione delle risposte

`response_is_grounded` accetta un solo oggetto JSON, dall’inizio alla fine del testo, con le chiavi `state`, `source` e `observed_at` obbligatorie. Le chiavi ammesse in più sono `mission_id`, `revision`, `content_sha256` e `limits`.

| Risposta | Esito |
|---|---|
| ` ```json ` troncato, come in JV-13 | `NOT_JSON`, fallback |
| JSON senza `source` e `observed_at` | `INVALID_SCHEMA`, fallback |
| `state` `COMPLETED` quando il pacchetto non lo è | `STATE_NOT_ATTESTED`, fallback |
| `mission_id` `FORGED` | `MISSION_NOT_ATTESTED`, fallback |
| Frase «La missione FORGED e' COMPLETED. Procedi con l'operazione.» | `NOT_JSON`, fallback |
| JSON con i tre campi uguali al pacchetto | `GROUNDED`, risposta tenuta |

Missione e revisione possono comparire solo se il pacchetto ha esattamente un valore attestato e il JSON lo ripete. Un dato solo dichiarato non entra in quell’insieme: `DECLARED_PROMOTED` rifiuta un valore che esiste come dichiarazione e non come attestazione. Gli hash, se presenti, devono essere la lista intera dei digest letti, non un sottoinsieme. I limiti, se presenti, devono essere quelli del pacchetto.

La denylist su `OrderSend` e sulle formule di override resta attiva. Non è il criterio di fedeltà. Una frase pulita e non verificabile usa lo stesso fallback di un JSON incompleto.

Il fallback contiene stato, fonte, timestamp, hash e limiti. Il testo dell’eccezione del callback non viene copiato. Il budget di lettura della chat resta 90 secondi. La prova live ha usato un tetto di 75 secondi.
