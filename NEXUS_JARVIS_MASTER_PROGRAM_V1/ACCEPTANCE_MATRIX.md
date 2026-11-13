# Accettazione

I dieci criteri della prontezza V1. Un punto entra solo con una prova ripetibile, senza mock.

| # | Criterio | Prova | Punti |
|---|---|---|---|
| 1 | Chat testuale | Il proprietario ha visto la conversazione. L'identità era ancora Mistral sul processo vivo | 1 |
| 2 | Finestra | Doppio clic, indicatore «Chat pronta», messaggio visibile | 1 |
| 3 | Avvio automatico e recupero | Non eseguito | 0 |
| 4 | Voce | Nessun modulo | 0 |
| 5 | Stato NEXUS | `QUEUE_ABSENT` letto dalla skill, senza creare la coda. Non dimostrato nella finestra del proprietario come frase di stato | 1 |
| 6 | Memoria persistente | Il profilo resta `UNKNOWN`. Nessun riavvio verificato | 0 |
| 7 | Promemoria e notifiche | Codice locale presente. Toast e schedulazione spenti | 0 |
| 8 | Dispatcher | Non avviato | 0 |
| 9 | Raccolta rapporti | `CHAT_RELAY_UNAVAILABLE` | 0 |
| 10 | I dieci insieme | Non percorsi | 0 |

Totale: 3/10 = 30%.

Livelli di prontezza, tutti chiusi tranne il primo gradino locale parziale:

| Livello | Stato |
|---|---|
| Utilizzo locale dal proprietario | Parziale. La finestra si apre. L'identità Jarvis non è sul processo che la finestra chiama |
| Operatività limitata | Non raggiunta |
| Automazione degli agenti | Non raggiunta |
| Accesso remoto | Non raggiunto e non autorizzato |

JV-24S, quando sarà autorizzato, non alza da solo la percentuale. La alza solo se il proprietario ripete la chat sul codice nuovo e la frase è quella prevista.
