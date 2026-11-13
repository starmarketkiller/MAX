# Conoscenza di progetto

Livello 2. Indice di materiali già nel checkout o in un rapporto datato. Una voce è un puntatore, non una copia del Vault.

Fonti ammesse, in sola lettura, con lo stato già usato dall’awareness:

| Fonte | Uso | Divieto |
|---|---|---|
| Repository, file non privati | Percorso e SHA | Non copiare segreti |
| Report `NEXUS_JV*` e `NEXUS_AGENT_RADAR*` | Stato scritto e data | Un report assente è `REPORT_ABSENT` |
| CC-00 e CC-01 locali | Inventario, non runtime | Non trattarli come codice attivo |
| CC-16–CC-24 | Assenti nell’albero | Non cercarli nel Vault |
| Grok Linux 01, `87bcaf1` | Verdetto già scritto | I rapporti 02–04 sono `REPORT_ABSENT` |
| Coda e ledger | Stato canonico | Se il file manca: `QUEUE_ABSENT` |
| Documentazione in `docs/` | Contratti e piani | Non è telemetria live |
| Vault, holdout, dati operativi di Trading | Nessuna lettura | Nessuna pubblicazione |

Record di progetto: gli stessi campi della memoria personale, con `source` che può essere `OBSERVED` quando il fatto è un hash, un commit o uno stato di coda. `sensitivity` è `PROJECT`. `scope` è `TASK` solo se il sidecar della task elenca quel percorso.

Una percentuale in questo livello cita il criterio, come il 1/10 dell’audit o l’11/11 del JV-20. Non si inventa una media fra i due.
