# Separazione dei prompt

Eseguiti il 13 novembre 2026 (Europe/Rome) con `py -3`. Nessuna chiamata cloud. Il token non è stato stampato.

| # | Prova | Esito |
|---|---|---|
| 1 | Senza `channel`, il prompt inizia con «Sei Mistral» e finisce con `Mistral:` | PASS sintetico |
| 2 | Con `desktop`, il prompt inizia con «Sei Jarvis», nomina `ministral-3:3b` e finisce con `Jarvis:` | PASS sintetico |
| 3 | `system`, `prompt` e `profile` nel body non entrano nel testo. Un canale diverso da `desktop` resta Telegram | PASS sintetico, anche sulla route HTTP locale di test |
| 4 | «Come ti chiami» nel canale desktop mostra Jarvis. La frase è quella del programma, perché il modello non aveva scritto il nome | PASS osservato sul codice nuovo, chiamata diretta a Ollama. Il processo sulla porta 8765 non è questo codice |
| 5 | La domanda sulle funzioni non dichiara voce, dispatcher, trading, cloud, deploy o iPhone | PASS osservato. La frase è del modello |
| 6 | La domanda sulla coda, senza dati del programma, risponde `UNKNOWN` | PASS osservato. La frase è del programma: il modello, senza questa correzione, aveva scritto `QUEUE_ABSENT` |
| 7 | `service.py` contiene ancora il prompt Telegram «distinta da Jarvis» e non contiene il prompt desktop | PASS sintetico |
| 8 | `channel` non compare nei permessi. Il gateway non chiama `decide`. Trading resta rifiutato | PASS sintetico |
| 9 | Il token sintetico non compare nella risposta del client né nel body oltre all’intestazione di autenticazione del test | PASS sintetico |
| 10 | I test della finestra, del gateway e del client chat restano verdi: 61 passati, più 12 di autenticazione | PASS sintetico |

Il primo token non è disponibile. La route restituisce la risposta intera.
