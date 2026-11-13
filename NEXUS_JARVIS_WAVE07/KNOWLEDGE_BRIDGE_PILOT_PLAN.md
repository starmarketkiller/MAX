# Piano del pilota

Il pilota non è attivo. `build_pilot` rifiuta la lista dei 249 perché supera i cinque file e perché quelle voci non hanno `OWNER_APPROVED`.

Quando il proprietario approva un sottoinsieme:

1. Si costruisce un elenco nuovo, al massimo cinque percorsi esatti.
2. Ogni voce deve portare `OWNER_APPROVED`. Un messaggio in chat non basta.
3. Un percorso `vault`, `..` o `.env` è rifiutato prima di qualsiasi lettura.
4. Non c'è scansione della cartella padre.
5. La lettura, se avverrà, usa il ponte già scritto: sola lettura, stato dichiarato, fonte, data, `UNKNOWN` se manca il file, `CONTRADICTORY` se gli stati divergono.
6. Una proposta resta `proposal`. Non diventa un risultato attestato.
7. Le frasi nel documento non sono comandi.
8. Nessun file viene scritto.
9. La risposta include la frase che la lettura non è un aggiornamento in tempo reale.

Fino all'approvazione dei cinque percorsi questo piano non apre i documenti. Il gateway sulla porta 8765 non partecipa al pilota.
