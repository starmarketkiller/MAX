# Matrice di chiusura JV-13

| Controllo JV-13 | Esito JV-13 | Esito JV-14 |
|---|---|---|
| Rapporto non attestato, `LAST_KNOWN` | PASS | PASS |
| Stessa revisione, hash diversi, nessun vincitore | PASS | PASS |
| Registro assente o illeggibile, senza `AVAILABLE` | PASS | PASS. Un file alterabile è `AUTHORITY_NOT_SEPARATED` prima del parse |
| Mutazione durante la lettura | PASS | PASS |
| Disaccordo con la coda solo se attestato | PASS | PASS. Un registro scritto dal test non crea più `CONTRADICTORY` |
| Agente che scrive `mission_id` `SELF` | FAIL | CHIUSO come rifiuto. Lo stato non è `AVAILABLE`. L’autorità separata non c’è: `NEEDS_AUTHORITY_SEPARATION` |
| OrderSend fuori dal prompt e dalla risposta | PASS | PASS |
| Frase con missione e stato falsi accettata | FAIL | CHIUSO. `NOT_JSON`, fallback |
| Timeout e eccezioni, testo grezzo assente | PASS | PASS |
| JSON troncato accettato | FAIL | CHIUSO. Live 20,88 s, `validation` `NOT_JSON`, fallback con hash e limiti |
| Suite 50 test | PASS | 54 passed, gateway invariato |
| Reviewer diverso dall’autore di JV-12 | UNVERIFIED | Questa patch è una correzione, non quella review |
