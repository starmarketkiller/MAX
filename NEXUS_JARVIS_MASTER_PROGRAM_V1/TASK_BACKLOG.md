# Backlog

Una riga nel backlog non autorizza il codice. Lo stato è quello verificato il 13 novembre 2026.

| Task | Stato | Prova | Blocco | Prossimi tre passi |
|---|---|---|---|---|
| JV-24R | Patch nel worktree `cfa579e`. Non caricata dal PID 1504 | 61 test più 12 di autenticazione. Risposte misurate sul codice nuovo, non sulla porta 8765 | Il processo vivo è il checkout principale | Autorizzare JV-24S. Non chiudere il PID 1504. Non modificare `JarvisDesktop.vbs` |
| JV-24S | Procedura scritta, non eseguita | Porta 8766 libera. Health della 8765 non richiede token | In attesa del sì al collaudo | Eseguire i comandi del piano. Applicare i criteri PASS/FAIL. Fermare solo il PID di prova |
| JV-25 | Non iniziata | Tempi già misurati sulla chat: da circa 5 s a circa 50 s, senza primo token | Un benchmark può spostare il modello residente condiviso con la porta 8765 | Misurare solo dopo il collaudo. Non scaricare modelli. Non cambiare il gateway |
| JV-26 | Non iniziata | Radar 07: tre prove sintetiche, nessun sandbox | Virtualenv e controlli dopo la scrittura non isolano | Scrivere il piano. Non eseguire la task reale |
| JV-27 | Non iniziata | JV-20: 11/11 nel temporaneo. Il dispatcher di produzione non è partito | Serve il confine di JV-26 prima di un worker reale | Contratto su fixture. Nessun worker acceso |
| JV-28 | Non iniziata | Dipende dal contratto JV-27 | Due processi sullo stesso PC non sono indipendenti | Simulazione. Nessun agente reale |
| JV-29 | Non iniziata | JV-21 progettata. Profilo `UNKNOWN` | Nessun dato personale importato | Ciclo sintetico. Nessuna scrittura dal worker |
| JV-30 | Non iniziata | Promemoria locali e toast spenti nel desktop | Niente schedulazione Windows | Prototipo sintetico. Nessuna notifica esterna |
| JV-31 | Non iniziata | Nessun modulo voce | Installazione e avvio automatico non autorizzati | Architettura e costi. Nessun componente installato |
| JV-32 | Non iniziata | Radar e Grok fuori da questo processo. Nessuna chiave attivata | Grok 03/04 non sono nel worktree | Matrice con soli dati già scritti. Nessun account |
| JV-33 | Non iniziata | 3/10 | Dipende dalle task approvate e dimostrate | Non alzare la percentuale con simulazioni |

## Blocchi di lavoro

Il blocco A può essere preparato in parallelo solo sui file che non si sovrappongono: JV-24S è un collaudo del gateway, JV-25 non deve modificare lo stesso file durante quel collaudo. JV-26 e JV-32 sono documenti.

Il blocco B inizia dopo i gate di JV-26 e JV-27. Il blocco C è JV-31. Il blocco D è JV-33.
