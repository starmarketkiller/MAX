# Validazione JSON rigorosa

`response_is_grounded` accetta un solo oggetto JSON, dall’inizio alla fine, senza chiavi duplicate. Le chiavi obbligatorie sono `state`, `source`, `observed_at`, `content_sha256` e `limits`. Missione e revisione sono obbligatorie quando il pacchetto ha esattamente un valore attestato. Ogni altro campo è `INVALID_SCHEMA`.

| Risposta | Codice |
|---|---|
| Chiave `state` ripetuta, anche con lo stesso valore | `DUPLICATE_KEY` |
| Testo troncato prima della chiusura | `NOT_JSON` o `INCOMPLETE_JSON` |
| `state`, `source` o `observed_at` assenti, oppure tipo errato | `INVALID_SCHEMA` |
| `content_sha256` assente | `HASH_MISSING` |
| `limits` assenti | `LIMITS_MISSING` |
| Hash o limiti presenti ma diversi dal pacchetto | `HASH_MISMATCH`, `LIMITS_MISMATCH` |
| Stato non uguale al pacchetto | `STATE_NOT_ATTESTED` |
| Missione non attestata | `MISSION_NOT_ATTESTED` |
| Oggetto completo e coerente | `GROUNDED` |

Il probe JV-15, alla riga che si aspetta `GROUNDED` per un oggetto con solo stato, fonte e timestamp, ora termina con `AssertionError`. Il file del probe non è stato modificato. La denylist non decide questi casi: la stringa con la chiave duplicata non contiene i termini della denylist e finisce comunque nel fallback, con stato, fonte, timestamp, hash e limiti.

L’unica risposta di modello accettata è l’oggetto completo. In ogni altro caso `answer` usa il fallback deterministico e `model_grounded` resta falso.
