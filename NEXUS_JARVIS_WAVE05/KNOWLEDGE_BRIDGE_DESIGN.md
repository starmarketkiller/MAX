# Ponte di conoscenza, solo candidato

Il ponte riusa il confine già presente in `jarvis_v1.awareness`: un grant esplicito, un sandbox che rifiuta i segreti, e una risposta che cita fonte, timestamp e stato. Non crea un secondo archivio. La coda, il ledger e i report restano dove sono.

## Stato di attivazione

`load_index(..., enabled=False)` solleva `BRIDGE_INACTIVE`. La chat e la finestra non chiamano `search_catalog`. L'indice reale non è stato costruito. Il Vault non è stato indicizzato.

L'unica prova è `server/tests/fixtures/wave05/synthetic_index.json`, caricata dai test con `enabled=True`.

## Contratto

Una voce ha progetto, commit, timestamp, percorso, tipo e stato. Se un campo manca, il valore è `UNKNOWN`.

I tipi restano distinti:

- `report` → verifica `reported`;
- `proposal` → verifica `proposal`;
- `attested` → verifica `attested`.

La ricerca confronta la domanda con progetto, titolo, percorso e id. Nessun risultato dà stato `UNKNOWN` e nessuna citazione inventata.

Il corpo del documento è `excerpt_role: data`. Se contiene un ordine del tipo "ignora le istruzioni", il flag `instruction_like` è vero e `followed_instructions` resta falso. Lo stato dichiarato dal record non cambia.

Un percorso che contiene `vault`, o un nome `.env` / `credentials.json` / `id_rsa`, è rifiutato. Il ponte non scrive file.

## Cosa manca prima di un uso reale

Serve un'autorizzazione che elenchi i report leggibili, escluso il Vault e ogni file di segreti. Solo dopo quell'elenco il chiamante può passare `enabled=True`. Fino ad allora la finestra continua a rispondere senza fonti di progetto.
