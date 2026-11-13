# Roadmap di completamento

Ordine imposto dalle dipendenze. Ogni milestone è un fatto osservabile, non una data.

| Priorità | Milestone | Dipende da | Manca | Prova | Costo | Rischio |
|---|---|---|---|---|---|---|
| 1 | Finestra che invia una frase e mostra la risposta del gateway | CLI e porta 8765 | Shell | Stesso PONG, senza terminale visibile all’utente | 0 euro. Tempo CPU, primo token lento come i 56 s di questa notte | Una seconda porta verso Ollama |
| 2 | Recupero: kill della finestra, riapertura, chat ancora valida | Milestone 1 | Avvio e stato UI | Il secondo PONG riesce senza riconfigurare il token a mano | 0 | Un avvio doppio del gateway |
| 3 | «Quali missioni sono aperte?» risponde `QUEUE_ABSENT` o l’elenco reale | Awareness | Collegamento chat → skill | La risposta contiene lo stato della skill, non un riassunto inventato | 0 | Trattare l’assenza come fallimento |
| 4 | Storico locale visibile | Ledger e ConversationStore | Vista | Una riga di ledger si rivede dopo aver chiuso la finestra | 0 | Trattare lo store come stato canonico |
| 5 | Promemoria su ledger, senza Telegram | Scheduler assente | Scheduler locale | Un promemoria sintetico compare nel ledger all’ora chiesta | 0 | Un invio esterno accidentale |
| 6 | Dispatcher solo dopo il guard sui file | JV-20 | Guardia in produzione, sì separato | Due task sullo stesso file: il secondo resta `QUEUED` | 0 finché il worker è locale | Claim doppio sul repository |
| 7 | Voce locale | Milestone 1 | Motore non scelto | Una frase entra dal microfono ed esce dallo speaker, sul PC | 0 se il motore è già locale. Nessun acquisto in questa roadmap | Mandare l’audio a un cloud |
| 8 | Notifica esterna | Milestone 5 e un sì | Recapito Telegram non verificato | Un messaggio di prova parte solo dopo il sì | 0 se il bot esiste già. Nessuna attivazione ora | Token nel repo |

Il premium resta dietro `allow_premium` e `premium_allowed`. Il Radar 03 resta spento. Gemini non entra in Jarvis da questo paese senza il perimetro dei servizi a pagamento già scritto nel Radar 03.
