# Matrice di priorità

I punteggi sono giudizi, non misure. Scala 0–5, dove 5 è il caso favorevole: più valore, più funzioni sbloccate, più riuso, più prontezza, più rischio tolto, meno costo, meno blocchi, meno permessi nuovi.

Pesi, che sommano a 100: valore 20, sblocco 20, riuso 15, prontezza 10, rischio 15, costo 10, dipendenze 5, autorizzazioni 5. Il totale è la media ponderata. Resta un giudizio.

Un gate vietato resta non eseguibile anche con un totale alto.

| Attività | Valore | Sblocco | Riuso | Prontezza | Rischio | Costo | Dipendenze | Permessi | Totale | Eseguibile ora |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| Collaudo annullamento e timeout | 5 | 5 | 5 | 4 | 5 | 5 | 4 | 3 | 4.75 | No. Serve il proprietario alla finestra |
| Pilota sui cinque file | 5 | 5 | 5 | 4 | 4 | 5 | 2 | 1 | 4.40 | No. Manca il sì |
| Decision memory in attesa | 4 | 4 | 5 | 3 | 5 | 5 | 5 | 4 | 4.35 | Sì. Non scrive documenti |
| Consciousness sui fatti già passati | 4 | 4 | 5 | 3 | 4 | 5 | 5 | 5 | 4.25 | Sì. Fatto, sintetico |
| Grafo evidenze minimo | 4 | 4 | 4 | 3 | 4 | 5 | 5 | 5 | 4.10 | Sì. Fatto, senza database |
| Chief of Staff | 5 | 4 | 3 | 1 | 3 | 3 | 1 | 1 | 3.20 | No. Dipende dai registri e dal sì |
| Accendere il ponte sui 249 | 3 | 3 | 4 | 2 | 1 | 4 | 1 | 0 | 2.60 | No. Gate |
| Aider reale sul repository | 3 | 3 | 3 | 1 | 1 | 2 | 1 | 0 | 2.15 | No. Gate |
| Vault, trading, dispatcher vero | 2 | 2 | 2 | 1 | 0 | 2 | 0 | 0 | 1.40 | No. Gate |

La riga più alta chiede il proprietario alla finestra, quindi non è eseguibile da qui. Le tre righe eseguibili e già autorizzate sono la decisione che non importa documenti, le cinque domande sui fatti già passati e il grafo in memoria.
