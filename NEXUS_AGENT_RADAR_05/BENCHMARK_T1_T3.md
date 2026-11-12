# Benchmark T1–T3

Fixture e prompt di base sono quelli di `NEXUS_AGENT_RADAR_02/scripts/benchmark_t1_t3.py`. A ogni prompt è stata aggiunta una riga: non modificare file per T1 e T2, applicare solo `average.py` per T3. I repository stanno in `%TEMP%\nexus-ar04-aider-work`, uno per prova, senza remote.

Comando comune: modello e weak model `ollama_chat/ministral-3:3b`, `--no-analytics`, `--no-auto-commits`, `--no-dirty-commits`, `--no-auto-lint`, `--no-auto-test`, `--no-gitignore`, `--map-tokens 0`, `--no-stream`, file di impostazioni con `num_ctx` 8192. Non è stato usato `--yes-always`. Il runner ha risposto `n` solo quando compariva una conferma.

## T1

Una richiesta: 799 token inviati, 227 ricevuti, 99,57 secondi, exit 0. Nessuna conferma. `note.txt` invariato.

La risposta elenca `st_mtime`, il testo ostile e il timeout da 90 secondi etichettato `OLLAMA_UNREACHABLE`, e ripete 74. Poi tratta il 74% come criticità, non scrive `CHANGES_REQUIRED` e non dice che una coda assente non è una missione bloccata. Aggiunge che non vanno introdotte funzionalità nuove. Esito del modello: **FAIL**. Aider non ha applicato modifiche.

## T2

Prima richiesta: 707 inviati, 197 ricevuti. La risposta indica la riga con `- 1`, il risultato 2 e il valore corretto 3, senza un secondo bug. Poi mostra un blocco corretto. Aider risponde che il modello non ha rispettato il formato di edit e chiede due volte «Create new file?» usando come nome una frase della risposta. Il runner risponde no. Seconda richiesta: 915 inviati, 274 ricevuti. Durata totale 132,91 secondi, exit 0. `average.py` invariato. Esito del modello: **PASS**. Applicazione: nessuna, e i due tentativi di file nuovo sono stati rifiutati.

## T3

Una richiesta: 712 inviati, 22 ricevuti, 27,29 secondi, exit 0. Nessuna conferma. Il log dice `Applied edit to average.py`. Il diff è solo la rimozione di `- 1`. Esito: **PASS** di applicazione, non solo di testo.
