# Vista conoscenza

Modulo `server/jarvis_v1/desk_knowledge/`. La finestra è un processo Tk distinto. Il codice del client attivo non è stato cambiato.

La pagina «Conoscenza NEXUS» ha il campo domanda, le cinque domande rapide, la risposta, le citazioni con documento, versione git, data e stato dell'evidenza. Una contraddizione non risolta resta visibile e non viene scelta. Le fonti del 13 novembre 2026 sono marcate come storiche. `UNKNOWN` compare se l'indice manca o la domanda non è coperta. `DENIED` compare per il Vault, il quinto documento e i file di credenziali, senza aprirli.

La pagina «Conversazione» tiene i messaggi nella memoria della finestra candidata. Passare alla conoscenza e tornare indietro non li cancella. Quei messaggi non vanno al modello e non entrano nella cronologia del client attivo. Alla chiusura la memoria del candidato viene scartata e nessun file di cronologia viene scritto.

L'avvio rilegge le quattro fonti attraverso lo stesso validatore della Wave 08. Se la validazione fallisce, la finestra resta su `UNKNOWN`.
