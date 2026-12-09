# Tempi

Misurati il 13 novembre 2026 sul gateway già in ascolto su `127.0.0.1:8765`, modello locale `ministral-3:3b`. Nessun avvio di servizio è stato fatto da questa missione. Il primo token non è disponibile: la route `/v1/jarvis/chat` restituisce la risposta intera.

| Misura | Valore | Nota |
|---|---|---|
| Health, gateway e Ollama | 43,16 ms. Entrambi raggiungibili | Tempo di connessione |
| Prima generazione senza contesto finestra | 50 456 ms | Caricamento caldo o freddo non separato dal modello. Risposta non appropriata: parlava di Telegram |
| Generazione con il contesto della finestra, prima frase | 11 205 ms | Risposta appropriata, mostrata in cronologia |
| Generazione successiva, stessa sessione | 19 034 ms | Risposta mostrata in cronologia |
| Timeout del client | 100 secondi, valore già presente | Non è scattato in queste prove |
| Primo token | assente | Non inventato |

Il PONG dell’audit, 56 359 ms, resta una prova di canale e non una prova di dialogo.

Durante l’attesa la finestra mostra: «Sto preparando la risposta sul computer. La prima frase può richiedere circa un minuto.»
