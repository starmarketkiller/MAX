# Schema del profilo

Un solo documento locale, modificabile, con `schema_version: 1`. Ogni campo ha `value` e `verification`. `value` può essere `null`. `verification` è `EMPTY` o `UNKNOWN` finché il proprietario non conferma. `CONFIRMED` richiede un gesto esplicito. `REJECTED` conserva il rifiuto della categoria, non un fatto dedotto.

| Campo | Contenuto ammesso | Default |
|---|---|---|
| `language` | Lingua e registro preferiti | `EMPTY` |
| `assistance_style` | Quanto dettaglio e quante istruzioni pratiche | `EMPTY` |
| `goals` | Obiettivi che il proprietario ha scritto | `EMPTY` |
| `work_preferences` | Orari e modo di lavorare dichiarati | `EMPTY` |
| `economic_constraints` | Solo vincoli generali, se la categoria è autorizzata | `EMPTY` |
| `agent_autonomy` | Livello massimo che il proprietario concede. Non scavalca il sidecar di una task | `UNKNOWN` |
| `approval_rules` | Copia umana delle regole già nei gate. Il proprietario può restringerle, non allentarle | `EMPTY` |
| `notification_preferences` | Canale e orario. Default: solo locale | `EMPTY` |

Origine di un valore confermato: `DECLARED`. Un’osservazione tecnica, per esempio «la porta 8765 era aperta», non entra nel profilo. Un’interpretazione del modello non entra finché non diventa `DECLARED` e `CONFIRMED`.

Il file non sta nel repository pubblico. Questo schema è la forma, non il contenuto.
