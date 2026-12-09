# Backlog

Una riga nel backlog non autorizza il codice. Lo stato è quello verificato il 13 novembre 2026, Europe/Rome, dopo Wave 04. JV-29, JV-30 e JV-31 conservano il significato originale. JV-38, JV-39 e JV-40 erano liberi.

| Task | Stato | Prova | Blocco | Prossimi tre passi |
|---|---|---|---|---|
| JV-24R | Patch nel worktree `cfa579e`. Non caricata dal PID 1504 | 61 test più 12 di autenticazione. Risposte misurate sul codice nuovo, non sulla porta 8765 | Il processo vivo è il checkout principale | Autorizzare JV-24S. Non chiudere il PID 1504. Non modificare `JarvisDesktop.vbs` |
| JV-24S | Procedura scritta, non eseguita | Porta 8766 libera. Health della 8765 non richiede token | In attesa del sì al collaudo | Eseguire i comandi del piano. Applicare i criteri PASS/FAIL. Fermare solo il PID di prova |
| JV-25 | Candidato misurato su 8766 | Primo token visibile sul gateway temporaneo. La finestra sulla 8765 resta a risposta intera | Attivare lo streaming sul PID 7532 richiede un sì nuovo | Non sostituire il gateway. Non scaricare modelli |
| JV-26 | Piano e lettura, confine assente | Account sandbox già presenti con lettura ereditata su MAX. VM non preparata | Creare un account o cambiare le ACL richiede un sì | Non riusare CodexSandboxUsers come confine. Non avviare Aider |
| JV-27 | Adattatore su fixture | TaskQueue esistente, dispatcher di produzione fermo | Il confine JV-26 manca | Nessun worker reale |
| JV-28 | Protocollo su fixture | Duplicati, review e permessi provati in processi sintetici | Due processi non sono un'approvazione | Nessun agente reale |
| JV-29 | Non iniziata | JV-21 progettata. Profilo `UNKNOWN` | Nessun dato personale importato | Ciclo sintetico. Nessuna scrittura dal worker |
| JV-30 | Non iniziata | Promemoria locali e toast spenti nel desktop | Niente schedulazione Windows | Prototipo sintetico. Nessuna notifica esterna |
| JV-31 | Non iniziata | Nessun modulo voce | Installazione e avvio automatico non autorizzati | Architettura e costi. Nessun componente installato |
| JV-32 | Non iniziata | Radar e Grok fuori da questo processo. Nessuna chiave attivata | Grok 03/04 non sono nel worktree | Matrice con soli dati già scritti. Nessun account |
| JV-33 | Non iniziata | 3/10 | Dipende dalle task approvate e dimostrate | Non alzare la percentuale con simulazioni |
| JV-34 | Candidato su 8766, attivazione ferma | Streaming, 401, canali desktop e telegram, chiusura socket, stato CANCELLED. Follow-up a 6079 ms | Sostituire il PID 7532. Fermare Ollama non è dimostrato | Attendere il sì. Collaudare la finestra solo dopo lo scambio |
| JV-35 | Lettura completata, setup fermo | Confronto account, VM e gruppo sandbox. Directory pilota inesistente | Nuovo account e ACL | Non creare l'utente. Non dare il repository reale |
| JV-36 | Candidato su fixture | Claim singolo fra due processi, lease morto BLOCKED, review respinta non promossa | Sostituire TaskQueue di produzione | Tenere il candidato fuori dal dispatcher |
| JV-37 | Prontezza, worker spento | Aider non è sul PATH di questo interprete. Il confine JV-35 non tiene | Isolamento dimostrato e sì all'agente | Nessun Grok, Codex, Claude o altro servizio esterno |
| JV-38 | Pacchetto pronto, scambio fermo | Route desktop senza flag sperimentale. Ricontrollo su 8766. PID 7532 e finestra 2388 invariati | Il sì esplicito alla sostituzione del gateway | Non avviare il candidato sulla 8765 prima del sì |
| JV-39 | Piano e ACL misurate | Il gruppo sandbox legge repository, cartella vault e `.env`. L'account nuovo non esiste | Creare l'account e applicare le negazioni | Non riusare CodexSandboxUsers. Non cambiare le ACL da soli |
| JV-40 | Catena sintetica su coda temporanea | Dispatcher di classe, review, digest, recovery e stop provati. Coda di produzione invariata | Il confine JV-39 e un gate sulla coda reale | Nessun agente reale e nessun dispatcher di produzione |

## Blocchi di lavoro

Il blocco A può essere preparato in parallelo solo sui file che non si sovrappongono: JV-24S è un collaudo del gateway, JV-25 non deve modificare lo stesso file durante quel collaudo. JV-26 e JV-32 sono documenti.

Il blocco B inizia dopo i gate di JV-26 e JV-27. Il blocco C è JV-31. Il blocco D è JV-33.

Wave 03 aggiunge quattro missioni. JV-34 dipende dal gateway vivo e non lo sostituisce. JV-35 precede qualunque worker. JV-36 sta accanto a JV-27 e non entra in TaskQueue. JV-37 aspetta il confine di JV-35.

Wave 04: JV-38 prepara l'attivazione e non la esegue. JV-39 misura le ACL e non le cambia. JV-40 riusa JV-27, JV-28 e JV-36 su directory temporanee.
