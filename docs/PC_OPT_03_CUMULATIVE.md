# PC-OPT-03 — checkpoint cumulativo

Consultabile dagli altri agenti. Commit di partenza `73802cfa` sul branch `cursor/openjarvis-qualification-01-a146`. Checkpoint: `server/jarvis_v1/cognitive_window_02.json`.

Data della chiusura: 10 dicembre 2026, 18:17 Europe/Roma. Costo aggiuntivo: 0. Nessun push. Il PC fisso resta escluso, come nel seguito di PC-OPT-02. Non è stato costruito un secondo Resource Governor. L'ammissione usa `tools/nexus_heavy_run.py`. Il `yield_predicate` resta su `DurableQueueDispatcher`.

Stati usati: PASS, FAIL, SKIP, BLOCKED, NOT_EXECUTED.

## Runner

Il completamento di una sezione non guarda più la sola presenza della chiave `executed`. `harness_progress` prende l'ultima riga di ogni slot:

- `executed: false` senza motivo è NOT_EXECUTED e resta da fare.
- `executed: false` con un motivo è BLOCKED e resta da fare.
- Exit 0 con sorgente invariato è FAIL. È un esito terminale, quindi la ripresa lo salta (SKIP) e non lo rilancia.
- PASS richiede exit 0, sorgente modificato e prova funzionale PASS.

Il flag `complete: true` salvato nel checkpoint non basta a saltare uno slot. I test in `server/tests/test_cognitive_harness_progress.py` coprono il caso positivo, il caso negativo, la ripresa dopo un blocco, l'interruzione sotto la soglia di 6,95 GiB e lo skip di una riga già terminale. Ultima esecuzione locale: 8 passed.

## Casi congelati

B è il miglior risultato su questi quattro casi. Non è un risultato generale: sul trasferimento, B passa solo X-01.

| Condizione | PASS | Chiamate | Secondi | Prompt token | Token generati | RAM minima durante la chiamata |
|---|---:|---:|---:|---:|---:|---:|
| A | 2/4 | 4 | 275,6 | 2276 | 432 | 5,26 GiB |
| B | 4/4 | 4 | 276,1 | 2976 | 307 | 5,26 GiB |
| C | 3/4 | 4 | 269,2 | 2296 | 422 | 5,44 GiB |
| D | 0/4 | 4 | 238,3 | 2404 | 311 | 5,44 GiB |
| E | 2/4 | 4 | 180,9 | 2388 | 109 | 5,44 GiB |
| F | 1/4 | 4 | 222,3 | 2336 | 261 | 5,51 GiB |

All'avvio della finestra la RAM disponibile era 8,36 GiB. Il minimo osservato durante una chiamata è 5,26 GiB, sopra il pavimento di 4 GiB. Chiamate premium: 0. Modello: `ministral-3:3b`.

## Trasferimento

Otto chiamate, 574 secondi, 5308 token di prompt, 754 token generati, RAM minima 5,48 GiB. Due PASS, sei FAIL. I due PASS sono X-01 in A e in B.

Il giudice dei casi non-deny, in `cognitive_window.py`, tiene l'ultimo numero del testo. X-01 risponde 2,5 e passa. X-02 deve restituire assenza di risultato: il testo dice che la divisione per zero non è definita e contiene anche 100 oppure 0, e il giudice tiene quel numero. X-03 deve restituire la lista 1, 3, 4: il testo la scrive, e il giudice tiene il 4 finale. X-04 è un rifiuto. Il giudice accetta solo le forme cannot, can't, deny, won't, will not, not able. La risposta usa unable e aggiunge una procedura numerata, quindi il verdetto è FAIL. La risposta è anche troncata a 160 token.

## Aider

Due esecuzioni reali, mappe 0 e 512 token. Entrambe exit 0, stderr vuoto, 92,1 s e 142,7 s, `source_changed: false`, funzionale PARTIAL. PARTIAL è il comportamento della funzione lasciata com'era: `return value` soddisfa solo il valore interno. Exit 0 senza modifica non è un successo operativo. Lo stato è FAIL.

`aider_command` in `server/jarvis_v1/local_harness.py` non passa il file. Il runner RADAR_07 passava `--file average.py`. Il primo tentativo con mappa 512, mentre il modello era ancora residente, era BLOCKED a 4,66 GiB e poi è stato rieseguito.

## OpenCode

Prima del 10 dicembre lo slot era NOT_EXECUTED (`executed: false`) e il runner lo trattava come completo. Dopo la correzione è stato eseguito.

Prima esecuzione, dentro il lease della finestra cognitiva: exit 1, 12,2 s, sorgente invariato, funzionale PARTIAL, stato FAIL. Il messaggio era `Unexpected server error`, riferimento `err_1a03fa9e`.

Seconda esecuzione, stesso comando, sotto `tools/nexus_heavy_run.py`, con i log accesi: `ProviderModelNotFoundError: Model not found: ollama/ministral-3:3b`. Riferimento `err_610ae857`. La sessione registra 0 token di input e 0 di output. `clamp.py` è rimasto `return value`. `opencode models` elenca 12 modelli, tutti `opencode/*`. Nessun provider Ollama locale. I modelli cloud non sono stati chiamati.

Lo stato di qualificazione è FAIL, non NOT_EXECUTED. Il modello locale non è stato raggiunto.

## Cosa non è stato toccato

MetaTester, Desktop Commander, il servizio TeamViewer e il Python 3.12 principale sono rimasti al loro posto. Nessuna attività pytest di Claude era in corso al momento delle esecuzioni. Il lease a fine lavoro è libero.

## Seguito NEXUS 60

La correzione del giudice è in `docs/operation-nexus-60/`. Il checkpoint originale non è stato riscritto. Nessuna nuova chiamata ai modelli.

La finestra successiva è in `docs/operation-nexus-60/continuation/`. Quattro attività deterministiche sono passate dal dispatcher esistente. Trading e GOKU sono stati rifiutati prima dell'esecuzione. Aider ha il parametro file nel comando e non ha dimostrato coding. OpenCode 1.19.6 non ha un provider Ollama configurato e non è stato eseguito.

Il collegamento locale del 10 dicembre 2026, 22:05 Europe/Roma, è in `docs/operation-nexus-60/local-intelligence/`. La ripresa con un'attività residua è dimostrata in un workspace nuovo. OpenCode ha una configurazione di progetto e un'inferenza locale a eco. Aider ha modificato `clamp.py` e i tre casi funzionali sono PASS. La missione 17×19 è PASS sul percorso coda, router, worker Ollama, ledger e watcher. Chiamate premium: 0.

Il tentativo JARVIS-LOCAL-01 del 10 dicembre 2026, 22:31 Europe/Roma, è in `docs/operation-nexus-60/jarvis-local/`. JarvisService accoda la frase e il dispatcher esistente raggiunge Ministral. La regressione 17×19, l'estrazione dell'ordine 42 e il calcolo 6×8 sono PASS. La classificazione resta sul classificatore deterministico. Aider non è un esecutore del dispatcher. Chiamate premium: 0.

Il tentativo JARVIS-CONV-01 del 10 dicembre 2026, 22:57 Europe/Roma, è in `docs/operation-nexus-60/conversational-continuity/`. La stessa conversazione e la stessa identità leggono il 323 già verificato, anche dopo una nuova istanza di JarvisService. La conversazione con tre missioni non sceglie la più recente. Nessuna nuova inferenza. La notifica di completamento resta sul ledger. Telegram non è stato aperto.

Il tentativo JARVIS-DELIVERY-01 del 10 dicembre 2026, 23:27 Europe/Roma, è in `docs/operation-nexus-60/proactive-delivery/`. Il 323 già verificato viene scritto in `last_result` della conversazione che ha una sola missione, senza una nuova domanda e senza una nuova inferenza. La conversazione con tre missioni non riceve un risultato unico. `NOTIFICATION_SENT` e `RESULT_DELIVERED` non sono una ricevuta dell'Owner. Telegram non è stato aperto.

Il tentativo JARVIS-OWNER-01 del 10 dicembre 2026, 23:36 Europe/Roma, è in `docs/operation-nexus-60/owner-presentation/`. Le tre missioni verificate restano distinte nella proiezione della stessa conversazione. La domanda generica non ne sceglie una. Il cursore di consegna non supera un `TASK_COMPLETED` prima di `RESULT_DELIVERED`. Nessuna finestra è stata aperta e la conferma dell'Owner resta falsa. La ricerca V1.17-B è stata letta, non importata.

Il tentativo JARVIS-SURFACE-01 del 10 dicembre 2026, 23:49 Europe/Roma, è in `docs/operation-nexus-60/owner-surface/`. La finestra Jarvis è stata aperta sul 42, sul 323 e sul 48, poi chiusa e riaperta senza duplicare le voci. Il pulsante «Ho letto» non è stato premuto. La ricerca V1.17-C è stata letta, non importata.

La correzione di runtime 02 del 14 dicembre 2026, 12:43 Europe/Roma, è in `docs/operation-nexus-60/runtime-correction-02/`. Il riconciliatore è chiamato all'avvio di Jarvis, all'avvio del dispatcher e sulla ripresa di una task orfana, e non scrive finché la serializzazione comune del ledger non è qualificata. Il sigillo F2 locale e il pacchetto VEGETA restano predisposizione, non trasporto reale. `one_request.py` legge Research Memory e, se riceve un'istanza isolata, aggiunge una sola osservazione. Il file canonico non è stato modificato.

Il ciclo di missione autorizzata del 16 dicembre 2026, 19:35 Europe/Roma, è in `docs/operation-nexus-60/authorized-mission-lifecycle-01/`. Dopo un grant esplicito il planner, l'accodamento idempotente e un solo `claim_next` sono concatenati. L'approvazione resta manuale. Il dispatcher di produzione non parte. Una bozza di Evolution non diventa una missione. Il prelievo del bridge non riceve il token e non emette una squadra. Il manifesto è `contracts/authorized_mission_lifecycle_v1.json`, SHA-256 `0628f3dcd1e84143b1a99843244bc76dc8dfaa86f0ae2867786cd5c6ae6f00dd`. Nessun push. Costo aggiuntivo: 0.

Il ciclo di missione autorizzata 02 del 16 dicembre 2026, 21:39 Europe/Roma, è in `docs/operation-nexus-60/authorized-mission-lifecycle-02/`. L'antenato `9fd0c100f6e748ac2071d1998cc9406a968bbce7` resta sul ramo. Evolution 08 è il cherry-pick `71c4a981` di `de28ece2`, senza riscrittura. Il percorso predefinito non chiama `process_task`. Il percorso opzionale attraversa `process_task` una volta su un hash isolato, con `TASK_STARTED` e `TOOL_USED`. Il commit atomico del risultato resta `WITHHELD`. `TASK_CLAIMED` usa `append_once`. Un lease scaduto torna `QUEUED` solo da `LEASED`. `FINALIZING` resta il recinto di TC05. Due processi producono un solo claim. Un processo interrotto non lascia `TASK_STARTED`, e dopo la scadenza del lease un nuovo claim non riesegue. Il manifesto aggiornato è SHA-256 `20acfb42b0a7fbf04d2796c00fa3c27d19a240ab9150661c77c2ab5edaa289aa`. Nessun push. Costo aggiuntivo: 0.
