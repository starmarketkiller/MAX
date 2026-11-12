# Confine di sicurezza Linux

Il computer di Grok Bot non è stato ispezionato. Le righe sotto separano ciò che la documentazione Cursor afferma da ciò che questo account non ha ancora mostrato. Nessun comando è stato lanciato su quella macchina e nessun privilegio è stato elevato.

## Chi controlla l'ambiente

Due controlli distinti:

1. Il membro dirige il Bot e approva le azioni. Il Bot non ha un'identità propria: agisce come il membro che ha fatto l'accesso.
2. Cursor esercita il controllo del fornitore. Ospita la microVM, sceglie il modello, può aggiornare l'immagine, e in Enterprise un amministratore può terminare, ricreare o cancellare il computer. Il ripristino puntuale gestito dal cliente non è disponibile. I backup giornalieri citati riguardano il control plane di produzione, non un ripristino del singolo computer a cura dell'utente.

Il controllo del sistema operativo dentro la VM non è il controllo del fornitore. Anche un utente Linux senza root resta su una macchina che Cursor può ricostruire.

## Dieci proprietà

| # | Proprietà | Documentazione | Questo account |
|---|---|---|---|
| 1 | Identità Linux | Utente del computer, non un account di servizio separato visibile al cliente | `UNVERIFIED` |
| 2 | Privilegi del processo | Il Bot esegue shell sul computer del membro | `UNVERIFIED` |
| 3 | Root o sudo | In Enterprise, «Allow Sudo on Bot Computers» è acceso per impostazione predefinita. Gli script di setup Enterprise dichiarano `sudo` disponibile. Il piano di questo account non è noto | `UNVERIFIED` |
| 4 | Cambio di utenti e permessi | Non dimostrato qui. Se sudo è disponibile, il Bot può cambiare permessi sul proprio computer | Non tentato |
| 5 | Isolamento fra sessioni | Fra utenti Cursor l'isolamento è hardware. Fra i Bot dello stesso utente non c'è un confine: file, cookie, sessioni del browser e credenziali da riga di comando sono comuni. Gli schermi non sono confini di sicurezza | Non misurato |
| 6 | Persistenza | Disco dichiarato durevole per i file in `/workspace`, lo stato del browser e gli accessi supportati. Ibernazione non è cancellazione. Update di computer, Recover e Reset conservano file e accessi già salvati e tolgono pacchetti e modifiche troppo recenti se il salvataggio non riesce | `PERSISTENCE_UNVERIFIED` |
| 7 | Lettura fuori dal workspace | Non misurata. La documentazione invita a tenere i progetti in `/workspace` e tratta le altre directory come sostituibili | `UNVERIFIED` |
| 8 | Chi legge i file creati | Ogni Bot dello stesso account, e il fornitore che ospita il disco | Non misurato |
| 9 | Chi modifica un checkpoint | Ogni Bot dello stesso computer. Un Reset Enterprise può sostituire il computer. Non esiste un ancoraggio che questo token Windows possa verificare | `UNVERIFIED` |
| 10 | Servizio con credenziali separate | Team Secrets, solo Enterprise, esistono nel processo dello script e non devono essere scritti sul disco. Non sono una chiave di firma separata dal Bot | Non presente |

## Classificazione

Una chiave privata di attestazione messa nella home o in `/workspace` sarebbe leggibile da ogni Bot dell'account e riscrivibile da chi controlla quel computer. Classificazione preventiva: **AUTHORITY_NOT_SEPARATED**. Nessuna chiave è stata creata, quindi la classe descrive il progetto, non un file trovato.

Il disco di questo account non è stato osservato. Classificazione: **PERSISTENCE_UNVERIFIED**. La documentazione non lo descrive come sandbox effimera di una singola richiesta, e non autorizza a chiamarlo persistente per NEXUS finché la prova in `GROK_READ_ONLY_DISCOVERY_PROMPT.md` non torna.

Un Linux remoto, anche isolato dagli altri clienti, non è una radice di fiducia. La radice richiede un custode che Jarvis e i Bot che scrivono i rapporti non possono leggere.
