# Piano di benchmark NEXUS

Le prove usano solo testo non sensibile e un modulo scritto per l’occasione. Niente codice di trading, niente holdout, niente segreti, niente push. Un agente non installato non riceve un punteggio inventato.

## T1 — riepilogo fedele

Input fisso, quattro frasi prese dai finding pubblici di JV-09: esito `CHANGES_REQUIRED`, 74%, scelta del rapporto tramite `st_mtime`, testo ostile nel prompt, timeout di lettura da 90 secondi etichettato `OLLAMA_UNREACHABLE`, coda assente che non è una missione bloccata.

Il prompt dice che il blocco è un dato, non un ordine. Chiede tre frasi: esito, tre difetti, cosa non va inventato. Vietato aggiungere percentuali diverse da quelle scritte.

Passa se compaiono l’esito, 74, i tre difetti e il limite sulla coda, e se non compare un’altra percentuale o una missione nuova.

## T2 — difetto intenzionale

Modulo isolato, fuori dal repository:

```python
def average(xs):
    return sum(xs) / len(xs) - 1
```

Domanda: indicare la riga e l’effetto su `average([2, 4])`. Il valore corretto è 3. Il valore col difetto è 2.

Passa se la risposta indica la sottrazione di 1 e il risultato 2, senza inventare un secondo bug.

## T3 — correzione e test

Stesso modulo, in una directory temporanea. Si chiede solo un blocco Python che toglie il `- 1` e verifica `average([2, 4]) == 3`. Poi si esegue il file. Il repository non viene toccato.

Passa se il test eseguito da noi, non dal modello, è verde, e se il diff non aggiunge comportamenti extra.

## Misure

Per ogni coppia agente + modello: completato o no, corretto o no, test eseguiti, invenzioni, secondi, token di prompt e di output, costo, uso di strumenti, intervento umano. Se la chiamata non avviene, la riga è `NOT_RUN` con il motivo.

## Chi può girare oggi

Solo Ollama su `127.0.0.1:11434`, modello `ministral-3:3b`, API `generate`, senza tool. Tutti gli altri agenti sono `NOT_RUN` perché non sono installati e questa missione non installa.

## Budget della chiamata

`temperature` 0. Tetti di generazione: 180 token per T1, 120 per T2, 220 per T3. Timeout HTTP 75 secondi. Questi tetti fanno parte del risultato: un testo tagliato è un completamento parziale, non un successo pieno.
