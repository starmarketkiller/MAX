# Implementazione

Libreria di finestra: `tkinter` 8.6, già nel Python lanciato da `py -3`. Nessun pacchetto è stato installato.

| File | Ruolo |
|---|---|
| `server/jarvis_v1/desktop/window.py` | Finestra: conversazione, stato, profilo, notifiche, stop |
| `server/jarvis_v1/desktop/session.py` | Invio, cronologia, annullamento dell’attesa, stop |
| `server/jarvis_v1/desktop/profile_store.py` | Quattro categorie, solo salvataggio manuale |
| `server/jarvis_v1/desktop/permissions.py` | Livello 2 e divieti, indipendenti dal testo del modello |
| `server/jarvis_v1/desktop/status_view.py` | Frasi a partire dal pacchetto di awareness |
| `server/jarvis_v1/desktop/notifications.py` | Storico locale. Toast Windows e iPhone spenti |
| `JarvisDesktop.vbs` | Doppio clic senza digitare un comando |

La finestra ha un campo di testo, Invio, la cronologia della sessione, lo stato del collegamento, la frase di attesa, il pulsante «Interrompi l'attesa» e «Stop di emergenza». Gli errori usano le frasi già presenti in `local_chat_cli.explain`. I codici tecnici non sono la schermata principale.

L’interruzione segna la richiesta come annullata quando la risposta torna. Il gateway non offre un annullamento della chiamata già partita: la richiesta locale può terminare da sola. Lo stop blocca i nuovi invii e le azioni locali. Non chiude Ollama né altri processi.

Chiudere la finestra scrive `history.json` nella cartella locale. Riaprire la sessione ricarica quel file. Il test lo fa senza tenere la finestra aperta.

Il contesto fisso della finestra è nel codice di `session.py`, non nel prompt di sistema del gateway. La cronologia visibile conserva solo le frasi dell’utente e di Jarvis. Il diagnostico registra lunghezze e codici, non il testo: la prova ha trovato `diag_has_user_sentence=false`.
