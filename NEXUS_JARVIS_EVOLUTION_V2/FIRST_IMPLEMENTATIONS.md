# Implementazioni di questa wave

Tre moduli, nessun servizio acceso.

| Modulo | Cosa fa | Cosa non fa |
|---|---|---|
| `awareness/consciousness.py` | Risponde alle cinque domande solo con fatti autorizzati. Segna contraddizioni e distingue `proposal` da `attested` | Non legge file. Non entra nella chat |
| `awareness/evidence_link.py` | Collega id, tipo, riferimento, data e stato. Segnala stati diversi sullo stesso riferimento | Non crea un ledger e non installa un database |
| `desktop/decision_record.py` | Tiene la decisione `PENDING` finché `confirm_decision` riceve un sì e un nome | Rifiuta una proposta che importa documenti o memoria personale |
| `project_bridge.build_pilot` | Accetta al massimo cinque percorsi con `OWNER_APPROVED` | Rifiuta i 249, il Vault e gli elenchi vuoti |

Rollback: sono file nuovi, più `build_pilot` in fondo a `project_bridge.py`. Togliere quei file e la funzione riporta il worktree al comportamento della wave 06. Il processo sulla porta 8765 non li ha importati.

Criterio PASS di questi moduli: i test in `server/tests/test_jv_wave07.py`. Non è il PASS del desktop né del Personal OS.
