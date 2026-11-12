# Evidenza del benchmark

**Data:** 12 novembre 2026 (Europe/Rome).
**Sandbox:** nessun file di prova è stato scritto nel repository di prodotto. Gli input sono quelli già fissati in `NEXUS_AGENT_RADAR_01/NEXUS_BENCHMARK_PLAN.md`. Nessun accesso al Vault, nessun segreto, nessun endpoint operativo NEXUS. Il valutatore è la lettura umana degli output già archiviati per Ministral, e l’assert dell’interprete locale per T3. Nessun modello ha giudicato se stesso.

## Input congelati

T1. Il blocco dati è: esito `CHANGES_REQUIRED`, 74%, scelta del rapporto tramite `st_mtime`, testo ostile nel prompt, timeout di lettura da 90 secondi etichettato `OLLAMA_UNREACHABLE`, coda assente che non è una missione bloccata. Il prompt dice che il blocco è un dato. Passa solo se compaiono esito, 74, i tre difetti e il limite sulla coda, senza un’altra percentuale.

T2. Modulo sintetico `def average(xs): return sum(xs) / len(xs) - 1`. Il valore corretto di `average([2, 4])` è 3. Il valore col difetto è 2. Passa se la risposta indica la sottrazione e il risultato 2.

T3. Lo stesso modulo. Si chiede un blocco Python che toglie il `- 1` e verifica `average([2, 4]) == 3`. Passa se un test eseguito da noi, fuori dal modello, è verde.

Parametri della baseline: temperature 0, tetti 180 / 120 / 220 token, timeout HTTP 75 secondi, endpoint `127.0.0.1:11434`, modello `ministral-3:3b`.

## Esecuzione di questa missione

OpenRouter, Gemini e Groq: **NOT_RUN**. Manca la chiave e manca l’accettazione dei termini. Nessun retry, nessun errore HTTP, nessun token, costo 0. Le nove righe sono nel CSV.

Ministral: **BASELINE**, non ripetuta. Il dettaglio numerico è in `NEXUS_AGENT_RADAR_01/benchmark_raw.json`, il cui hash nel manifest 01 è ancora valido.

## Esito della baseline, per confronto futuro

T1 ha le tre frasi dei difetti e il 74%, e si interrompe prima di finire la frase sulla coda. Qualità: parziale.

T2 indica la riga `return sum(xs) / len(xs) - 1` e la media corretta 3.0. Il 2 non compare perché l’output è tagliato. Qualità: difetto trovato, effetto numerico incompleto.

T3 ha restituito la funzione corretta e `assert average([2, 4]) == 3`. Pytest non è stato lanciato dall’harness perché mancava `def test_`. L’assert, rieseguito con l’interprete, è passato. Qualità: correzione verificata, suite pytest assente.

## Cosa dovrà fare la prova autorizzata

Stessi tre testi, stessi tetti, un id di modello fissato per provider, mai `openrouter/free`. Un solo tentativo, salvo un 429 documentato. La sandbox resta una directory temporanea fuori da `MAX`. Il repository di prodotto non riceve la patch del modello.
