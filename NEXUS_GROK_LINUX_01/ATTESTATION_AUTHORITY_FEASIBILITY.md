# Fattibilità dell'autorità di attestazione

Baseline locale: commit `fc6d165`, review in `C:\Users\User\ClaudeWork\NEXUS-AUDIT\JV17`, firma Ed25519, digest SHA-256, checkpoint anti-rollback non superato sul PC Windows.

Nessuna chiave definitiva è stata generata. Nessun servizio di firma è stato creato. Nessuna credenziale è stata depositata sul computer remoto.

## Requisiti

| Requisito | Stato rispetto a Grok Bot |
|---|---|
| Chiave privata illeggibile per Jarvis Windows | Possibile solo se la chiave non viene mai copiata sul PC e l'esecuzione locale di Grok Bot resta su Never allow. Non è stato verificato su questo account |
| Chiave illeggibile per gli agenti che scrivono i rapporti | Non soddisfatta se la chiave sta sul computer condiviso dai Bot dello stesso utente |
| Approvazione indipendente prima della firma | Non dimostrata. Auto Review è un modello di controllo delle azioni, non un revisore del rapporto NEXUS |
| Checkpoint persistente e protetto | Il disco è dichiarato durevole dal fornitore e `PERSISTENCE_UNVERIFIED` per questo account. Ogni Bot dello stesso computer può sostituire un file in `/workspace` |
| Radice pubblica ancorata sul PC NEXUS | Non esiste ancora un'impronta consegnata da un custode esterno e confrontata a mano |
| Replay e rollback | Il codice JV-16 li rifiuta solo finché il watermark è tenuto da chi non può riscriverlo. Un file sul computer Grok non è quel watermark |
| Revoca e rotazione | Il formato JV-16 le prevede. Il computer Grok non aggiunge un custode |
| Backup e recupero | Recover e Reset del computer possono perdere le modifiche non salvate. Il ripristino puntuale del singolo computer non è offerto al cliente. Non è una procedura di recupero di una chiave |

## Gestione chiavi del fornitore

Team Secrets è Enterprise, vale solo per gli script di setup, sparisce alla fine del processo e la documentazione avverte di non scriverlo sul disco perché ogni Bot del membro potrebbe leggerlo. La secure secret card tiene un valore fuori dalla chat e dichiara di non mostrarlo al modello. Non è documentata come funzione di firma Ed25519. Non va usata come chiave di attestazione.

Non esiste, nella documentazione letta, un HSM o un KMS indipendente dal workspace del Bot e adatto al contratto JV-16.

## Conclusione

Salvare la chiave privata nella home Linux di Grok è **AUTHORITY_NOT_SEPARATED**. Il computer può, in un secondo tempo, verificare firme pubbliche su fixture sintetiche. Non è il custode della chiave. Il terzo verdetto è **NEEDS_EXTERNAL_KEY_CUSTODY**, indipendentemente dalla capacità del Bot di programmare.
