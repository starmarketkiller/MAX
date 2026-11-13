# Revisione di sensibilità sui metadati

13 novembre 2026, Europe/Rome. Esaminati i metadati dei 249 candidati in `NEXUS_JARVIS_WAVE06/SOURCE_ALLOWLIST.json`. Nessun documento è stato aperto. Il Vault non è stato elencato.

## Distribuzione

| Categoria | Voci |
|---|---:|
| Rapporti Jarvis | 136 |
| Radar agenti | 82 |
| Decisioni e blocchi | 13 |
| Control Center | 10 |
| Registri di attività | 6 |
| Revisioni indipendenti | 2 |

Due copie dello stesso percorso compaiono spesso, una in MAX e una in MAX-wave01. Non sono due fonti indipendenti.

## Esclusioni già applicate

Vault, nomi che contengono Vault, `.env`, worktree `.claude`, percorsi MT5 e la home di Windows. `activation` del file è `NOT_GRANTED`. `recursive_grant` è falso.

## Limite

La classe `PROJECT_DOCUMENT` dice solo dove sta il file. Non dice se dentro ci sono segreti. Per questo il pilota propone cinque percorsi e lascia gli altri 244 fuori. Anche i cinque restano non concessi finché il proprietario non risponde su ciascuno.
