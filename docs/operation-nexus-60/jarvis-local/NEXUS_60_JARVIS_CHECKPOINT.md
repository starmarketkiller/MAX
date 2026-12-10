# NEXUS 60 — Morning Page, esecuzione locale di Jarvis

Tentativo: JARVIS-LOCAL-01. Misura: 2026-12-10 22:31:51 Europe/Rome. OID di partenza: `c9a578345cfc7ae16168c86b939328fd70325a44`.
NEXUS-60-JUDGE, `continuation/` e `local-intelligence/` restano i file delle consegne precedenti.

## Integrazione

- JarvisService registra `local_cognitive` sul proprio orchestratore.
- Una frase del percorso conversazionale crea la missione in coda. `handle` non chiama il modello.
- Il dispatcher esistente esegue la missione. Stato della regressione 17×19: COMPLETED.
- Una nuova istanza legge il risultato. Arresto controllato: True.
- Watcher approved: False.

## Capacità funzionale

- Regressione 17×19: PASS. Risposta visibile: {'template_id': 'local_cognitive', 'task_id': 'TASK_6BF8ED62F0AC', 'answer': 323, 'summary': 'Risposta verificata: answer=323'}.
- Estrazione: PASS.
- Calcolo nuovo: PASS.
- Classificazione deterministica: PASS, classe FOLLOW_UP, chiamate modello 0.
- OpenCode resta inferenza locale a eco. Aider resta il caso clamp già misurato e non è un esecutore del dispatcher.

## Conformità delle risorse

- Ammissione cognitiva: 6.95 GiB. Pavimento durante la chiamata: 4.0 GiB.
- `call_local_model` controlla il lease e non interrompe la richiesta in corso.
- Un nuovo carico si sospende se `yield_predicate` segnala meno di 4 GiB.
- `dispatcher.stop` scrive `DISPATCHER_STOPPED`. Un task rimasto RUNNING dopo un crash diventa BLOCKED alla nuova istanza, senza replay.
- Violazioni in questo tentativo: nessuna.

| Caso | Secondi | Token prompt | Token generati | RAM minima GiB | Chiamate |
|---|---:|---:|---:|---:|---:|
| product_17_19 | 33.13 | 580 | 9 | 4.723 | 1 |
| destination | 32.49 | 589 | 9 | 4.829 | 1 |
| bottles | 33.061 | 585 | 8 | 4.712 | 1 |

- Chiamate modello del tentativo JARVIS-LOCAL-01: 3. MetaTester 2. TeamViewer_Service 1.

## Limiti residui

- Il dispatcher di questa finestra è stato avviato e fermato. Nessun servizio permanente.
- Aider non è passato dal dispatcher, quindi non è un esecutore operativo.
- OpenCode non è un esecutore di coding.
- Chiamate premium: 0. Interventi manuali: 0.

## Continuità

- F-RL-19 resta: remaining_after_stop=[], resumed_steps=0.
- Crash simulato: stato BLOCKED, lo stop del processo interrotto è assente (False), lo stop dell'istanza di recupero è True.

## Prossimo collegamento

- Far leggere a JarvisService il risultato verificato nella stessa conversazione che ha creato la missione, senza una seconda conversazione di lettura.
