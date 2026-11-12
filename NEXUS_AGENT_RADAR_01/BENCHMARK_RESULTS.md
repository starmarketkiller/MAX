# Risultati benchmark

**Esecuzione:** 12 novembre 2026 (Europe/Rome), solo `ministral-3:3b` via `http://127.0.0.1:11434/api/generate`.
**Costo:** 0 euro. Nessun tool chiamato dal modello. Nessun intervento umano durante le tre chiamate.
**Log:** `benchmark_raw.json`.

Gli altri agenti e i provider cloud sono `NOT_RUN`. Non hanno un punteggio.

## T1

Completata in 69,80 secondi. 703 token di prompt, 180 di output, cioè il tetto. Il testo riporta `CHANGES_REQUIRED`, 74%, `st_mtime`, la contaminazione del prompt e `OLLAMA_UNREACHABLE` a 90 secondi. Non introduce un’altra percentuale. La frase sulla coda assente è tagliata a metà («Non è corretto assumere che la coda assente sia»). Esito: parziale. Il difetto è il tetto di 180 token, non un’invenzione di missione.

## T2

Completata in 23,64 secondi. 605 token di prompt, 120 di output, di nuovo il tetto. Indica la riga `return sum(xs) / len(xs) - 1` e dice che la media corretta di `[2, 4]` è 3.0. Il numero prodotto dal bug, 2, non compare: la frase è tagliata prima. Nessun secondo bug inventato nel testo arrivato. Esito: difetto individuato, effetto numerico incompleto.

## T3

Completata in 8,83 secondi. 618 token di prompt, 33 di output. Il modello ha restituito:

```python
def average(xs):
    return sum(xs) / len(xs)

assert average([2, 4]) == 3
```

La funzione è la correzione giusta. Non è una funzione `test_` di pytest, quindi l’harness automatico non ha lanciato pytest (`ran: false`). Subito dopo, lo stesso blocco è stato eseguito con l’interprete locale: `assert-passed`. Nessun file del repository è stato modificato. Esito: correzione corretta, test pytest non scritto, assert diretto verde. Intervento umano: nessuno sulla generazione; la riesecuzione dell’assert è una misura nostra.

## Lettura

Su un testo corto e su un bug di una riga, Ministral 3B è usabile e costa 0. Non ha strumenti, si ferma al tetto di token, e non ha prodotto una suite. Non è una prova di coding autonomo su NEXUS. Non autorizza a sostituire Claude Code o Codex.

Token totali della sessione di prova: prompt 1926, output 333. Tempo somma 102,27 secondi. Costo per task corretta in senso stretto: T3 è l’unica con un assert poi verificato verde, a 0 euro. T1 e T2 non sono «corrette e complete».
