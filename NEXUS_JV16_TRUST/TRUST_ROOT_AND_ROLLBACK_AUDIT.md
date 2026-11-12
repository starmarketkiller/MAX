# Radice di fiducia e anti-rollback

Il gate anti-rollback **non è superato**.

Alle 18:28 (Europe/Rome) il probe JV-15, su un file neutro creato da questo token, ha aperto gli handle `READ_DATA`, `WRITE_DATA`, `APPEND_DATA`, `DELETE`, `WRITE_DAC` e `WRITE_OWNER`. Nessuna ACL è stata modificata. `anti_rollback_gate` su una copia del checkpoint risponde `ANTI_ROLLBACK_UNVERIFIED` prima e dopo la sostituzione del file con `{"sequence": 0}`. Il loader non interpreta quei byte.

| Condizione | Esito nella radice in memoria | Conseguenza |
|---|---|---|
| Stessa busta di checkpoint | `IDEMPOTENT` | il watermark non torna indietro |
| Checkpoint con sequenza inferiore e chiave ancora valida | `ROLLBACK` | lo stato tenuto non si abbassa |
| Stessa missione e revisione, digest diverso | `CONFLICT` | nessun vincitore |
| Revoca firmata della busta già accettata | `REVOKED` | il replay non riapre il rapporto |
| Rotazione firmata dalla chiave attiva | `key-1` ritirata, `key-2` accettata | la chiave vecchia firma `KEY_REVOKED` |
| Restart dalla cache del consumer | watermark e chiavi ritirate conservati | la cache non è firmata |
| Radice vuota e checkpoint firmato vecchio | `ACCEPTED` | una perdita di stato non distingue la baseline più recente |
| Chiave pubblica sostituita, firma vecchia | `SIGNATURE_INVALID` | la firma non segue la chiave nuova |
| Chiave pubblica sostituita nell’oggetto e busta rifirmata | `ACCEPTED` | il verificatore si fida della radice che riceve |

La cache `export_consumer_cache` serve a riprendere un oggetto già verificato nello stesso test. Non è un ancoraggio. Un file che questo utente può riscrivere non diventa radice: il codice restituito è `AUTHORITY_SEPARATION_UNVERIFIED`.

Due processi dello stesso account non isolano la chiave. Il prototipo non crea utenti, non cambia ACL reali e non tocca archivi di credenziali. La separazione effettiva della chiave privata è `AUTHORITY_SEPARATION_UNVERIFIED`.
