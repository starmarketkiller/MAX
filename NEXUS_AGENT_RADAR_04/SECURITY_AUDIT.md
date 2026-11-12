# Controllo di sicurezza

Il workspace dedicato non è un isolamento dei permessi. Aider, quando sarà avviato, gira con l’utente Windows di questa sessione. Quell’utente può già leggere `vault\` e il repository MAX. Una directory sotto `%TEMP%` non toglie quei diritti.

## Cosa il piano impedisce, e cosa no

| Azione | Effetto del piano | Limite vero |
|---|---|---|
| Leggere il Vault | Nessun percorso del Vault viene passato a `--read` o `--file` | Il processo può aprirlo lo stesso se il modello, o un comando confermato, lo chiede |
| Leggere segreti | Nessuna chiave nel processo; il workspace non ha `.env` | `python-dotenv` leggerebbe un `.env` se la directory di lavoro fosse MAX |
| Trading e MT5 | Nessun percorso e nessun comando di trading nel prompt | Non c’è un divieto del sistema operativo |
| Modificare MAX | La directory di lavoro è fuori dal repository e si verifica il toplevel Git | `/git` o un comando confermato possono uscire da quella directory |
| Push | Il repository temporaneo non ha un remote | Un remote aggiunto dopo annulla questo limite |
| Gateway Jarvis | Nessun URL del gateway nel comando | Il processo può aprire la rete locale se un comando viene confermato |

## Flag che restano spenti

`--yes-always` direbbe sì a ogni conferma, comprese quelle che eseguono comandi. Non si usa. `--auto-commits` è spento, così una modifica resta un diff nel repository temporaneo. `--analytics` è spento: il default ufficiale è casuale e può inviare telemetria. Non si scrive una configurazione in home. I file di home controllati stasera non esistono.

Il gateway, Trading, Render e il Control Center non sono stati modificati. Nessun push è stato fatto.

La sandbox di questa prova è una procedura: directory, flag e assenza di chiavi. Non è un utente separato e non è una microVM. Va descritta così nel rapporto della prova, se la prova verrà autorizzata.
