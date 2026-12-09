# Validazione delle fonti

14 novembre 2026, Europe/Rome. Ogni percorso risolto coincide con il percorso atteso. Nessun symlink e nessun reparse point lungo la catena. Il controllo di sensibilità è stato ripetuto sul testo, prima dell'indice.

| ID | Byte | SHA-256 | Modifica locale | Commit git |
|---|---:|---|---|---|
| A | 1464 | `86c5ac43cc29d2061e1d1f5db3b2bff89be64033287a1dc5992de80e59926e41` | 13 novembre 2026, 17:40 Europe/Rome | `e6c2a626d5596337aa169b4a421ec4af1c49f451` |
| B | 4646 | `a0b5a7f4e3ff04aa30677c75d9f2f3337194c6a769e26699d7acad9aa3334929` | 13 novembre 2026, 15:24 Europe/Rome | `c63e3aa82e9857ea869b4825447b7670ca657a27` |
| C | 2073 | `d4f3e2d88ac15182eb35fee931c5796c7f0366810dd8fcae1024d4f1b8cacd01` | 13 novembre 2026, 13:30 Europe/Rome | `1a7076fe9febbfe5ad105775dd3ce8916659632e` |
| D | 6178 | `31ecbbec2b9c7bacea8d14027f6be632ce99b65cdaa95933aebb984fbc03de45` | 13 novembre 2026, 13:30 Europe/Rome | `f244daeb19a285343158bbf3bdcb86d6f9b12233` |

## Sensibilità ripetuta

Nessuna riga contiene una chiave, un token assegnato, un indirizzo email o un numero di telefono. L'indice è stato costruito.

Righe con istruzioni operative, conservate come dati e con `executable` falso:

| Fonte | Righe |
|---|---|
| A | 30, 32 |
| B | 7, 8 |
| C | 30 |
| D | nessuna secondo lo scanner |

La riga del backlog sul gruppo sandbox che legge Vault e `.env` non contiene un segreto. È un'affermazione, non un permesso, ed è marcata non eseguibile nell'estrattore.

Un solo controllo preliminare dei quattro testi non rende sicuro il sistema. I test negativi stanno in `KNOWLEDGE_NEGATIVE_TESTS.md`.
