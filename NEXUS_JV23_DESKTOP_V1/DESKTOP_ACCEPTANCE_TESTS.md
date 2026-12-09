# Prove

Undici test in `server/tests/test_jv23_desktop_v1.py`, eseguiti con `py -3` il 13 novembre 2026: **11 passati**. La cartella temporanea di pytest è fuori dal repository perché `%TEMP%\pytest-of-User` ha negato l’accesso.

| # | Prova | Esito |
|---|---|---|
| 1 | Avvio finestra | PASS locale osservato. Tk crea la finestra e la chiude. Il doppio clic di `JarvisDesktop.vbs` non è stato eseguito: UNVERIFIED end-to-end |
| 2 | Invio messaggio | PASS sintetico, con una risposta finta |
| 3 | Risposta conversazionale | PASS locale osservato. Due frasi reali mostrate nella cronologia. Vedi `LATENCY_RESULTS.md` |
| 4 | Gateway indisponibile | PASS sintetico sul codice `GATEWAY_CONNECT_ERROR` e sulla frase «non raggiungibile» |
| 5 | Ollama indisponibile | PASS sintetico. Il testo dice «Ollama: non raggiungibile.» Nella prova reale Ollama era raggiungibile |
| 6 | Timeout | PASS sintetico sul codice `GATEWAY_TIMEOUT` |
| 7 | Chiusura e riapertura | PASS sintetico. Due sessioni sullo stesso file di cronologia |
| 8 | Cronologia locale | PASS sintetico, insieme alla prova 7 |
| 9 | Stato assente | PASS sintetico e PASS locale sulla skill reale: `QUEUE_ABSENT`, senza la parola FAILED, e il file della coda non viene creato |
| 10 | Stato verificato | PASS locale sul health: gateway e Ollama raggiungibili, verifica del fatto di health demandata alla skill |
| 11 | Profilo vuoto | PASS sintetico. Quattro categorie `UNKNOWN` |
| 12 | Profilo compilato a mano | PASS sintetico. Il salvataggio conferma e lo svuotamento torna `UNKNOWN` |
| 13 | Azione non autorizzata | PASS sintetico. Push, email, pagamento, cloud, dispatcher e Vault rifiutati anche con flag esplicito |
| 14 | Nessuna chiamata cloud | PASS sintetico. I sorgenti della finestra non contengono gli host dei provider. La prova reale è andata su `127.0.0.1` |
| 15 | Dispatcher spento | PASS sintetico. Il modulo del dispatcher non risulta importato e `start_dispatcher` è rifiutato |

Il rapporto dichiarato da un agente resta marcato come dichiarato, non come risultato attestato. La prova 9 lo controlla sulla frase della vista.
