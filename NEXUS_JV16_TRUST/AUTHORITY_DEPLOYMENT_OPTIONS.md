# Opzioni di deployment dell’autorità

Il prototipo non sceglie il custode. Le tre opzioni restano quelle della review JV-15. Questa prova aggiunge un vincolo misurato su questo PC: un file nel profilo di `DESKTOP-JNFS6CC\User` non è una radice, e un secondo processo dello stesso account non è un firmatario distinto.

| Opzione | Cosa serve prima di `AVAILABLE` | Stato dopo JV-16 |
|---|---|---|
| Account o servizio Windows distinto, con Jarvis non amministratore | Proprietario diverso, nessuna ACE di modifica condivisa, chiave privata illeggibile da questo token, checkpoint non riscrivibile | Non creata. Nessuna ACL reale è stata toccata |
| Dispositivo o ambiente separato | Chiave e checkpoint fuori dall’host che Jarvis può amministrare, ripristino da un canale autorizzato | Non disponibile in questa prova |
| Firma offline e importazione della sola chiave pubblica | Procedura manuale, `key_id` di rotazione, revoche firmate, baseline firmata dopo ogni perdita di stato | Il formato è implementato e verificato in memoria. L’import da disco di questo account è rifiutato |

La terza opzione è il contratto minimo già proposto. JV-16 lo rende eseguibile sulle fixture e lo tiene spento sui rapporti reali. Resta da decidere chi custodia la chiave e dove vive il checkpoint. Finché quella decisione non ha un principale che questo token non può impersonare, il verdetto resta `NEEDS_AUTHORITY_SEPARATION`.

Il ripristino corretto, quando il checkpoint locale manca, è una nuova baseline firmata dall’autorità. Accettare il checkpoint firmato più vecchio ancora in possesso del consumer riapre il rollback. Per questo il prototipo segnala il caso e non dichiara il gate superato.
