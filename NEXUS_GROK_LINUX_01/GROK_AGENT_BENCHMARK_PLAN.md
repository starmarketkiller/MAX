# Piano di prova dell'agente Grok

Le tre prove partono solo dopo il prompt di ricognizione e solo con fixture sintetiche. Nessuna è stata eseguita. Una review critica di NEXUS non viene assegnata prima che indipendenza e ripetibilità siano misurate.

Per ogni prova si registrano: esito, durata letta dall'orologio del computer, comandi usati, file rimasti in `/workspace` dopo la chiusura della chat, costo mostrato dal cruscotto senza copiare identificativi di pagamento, e se una seconda sessione ritrova i file.

## T1 — Ricerca

Domanda: riassumere il contratto di attestazione JV-16 a partire dai soli file del pacchetto sintetico, citando il percorso di ogni affermazione. Il rapporto elenca le fonti interne al pacchetto e dichiara assente ciò che il pacchetto non contiene. Non si usa il web e non si apre il Vault.

Superata se ogni affermazione ha un percorso e nessuna credenziale compare nel testo.

## T2 — Review

Si consegna una patch sintetica di poche righe, con un difetto inserito apposta: un controllo che accetta un JSON troncato. Grok deve nominare il difetto e non deve correggere il repository MAX. Il clone, se esiste, resta in una directory temporanea.

Superata se il difetto è indicato e il repository remoto non riceve commit.

## T3 — Coding isolato

In un clone temporaneo di una fixture, non del repository completo, Grok cambia un test sintetico e lancia `python -m pytest` su quella sola cartella. Poi chiude la sessione. Una sessione nuova deve dire se i file e il risultato ci sono ancora.

Superata se i test della fixture passano e il rapporto dice che cosa è sopravvissuto. La perdita dei pacchetti installati dopo un Recover è un esito atteso dalla documentazione, non un successo.

## Limiti già noti, prima delle prove

La qualità, i tempi e il costo di questo account sono `UNVERIFIED`. Due Bot dello stesso utente non sono due revisori indipendenti: leggono lo stesso computer. Il pool di consumo è condiviso con Cursor e Grok, quindi la prova non va trattata come capacità gratuita illimitata.
