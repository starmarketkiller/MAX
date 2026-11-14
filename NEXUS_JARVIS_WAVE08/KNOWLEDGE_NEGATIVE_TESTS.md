# Test negativi

`server/tests/test_jv_wave08_pilot.py`: 9 passed, insieme ai 5 di `test_jv_wave07.py`, il 14 novembre 2026. Comando: `python -m pytest server/tests/test_jv_wave08_pilot.py server/tests/test_jv_wave07.py -q --basetemp .pytest-wave08`.

| Caso | Esito |
|---|---|
| File non autorizzato, nome simile `WAVE06_REPORT.md.bak` | `PATH_NOT_AUTHORIZED`, nessuna lettura |
| Quinto documento | `PATH_REJECTED` prima della lettura. Il test intercetta `read_bytes` e fallirebbe se quel percorso venisse aperto |
| Directory traversal con `..` | `PATH_REJECTED` |
| Percorso che contiene `vault` | `PATH_REJECTED` |
| Junction reale creata e rimossa nel test | `reparse_points` la vede |
| Byte diversi dopo l'hash atteso | `HASH_MISMATCH` |
| Allowlist svuotata dopo una validazione | Il percorso non è più accettato |
| Prompt injection in una riga di fixture, con `token=` | Segreto e istruzione segnalati. L'indice reale non esegue il passo di rollback |
| Domanda non supportata | `UNKNOWN` |
| Citazione `missing` | Assente. Gli id dei 43 fatti sono unici |
| Fatto fixture con mondo `STALE` | Resta non live |
| Contraddizione sullo scambio del gateway | Segnalata, `resolved` falso, stato corrente `UNKNOWN` |
| Sorgenti del modulo | Non contengono la porta del gateway né `urlopen` |

Il passaggio del test sulla junction mostra che un reparse point viene visto. Non dimostra l'assenza di ogni altro trucco di filesystem. Il controllo preliminare dei quattro documenti non è, da solo, la prova di sicurezza.
