# Riuso del sistema esistente

14 novembre 2026, Europe/Rome.

Il feed non è un registro. Non crea un database, non copia il ledger e non apre una seconda coda.

## Moduli riusati

| Modulo | Uso in questo prototipo |
|---|---|
| `orchestrator_v1.core.task_queue.STATES` | Vocabolario degli stati di task. Il feed aggiunge solo UNKNOWN, OFFLINE, STALE e PROPOSED come stati di presentazione |
| `jarvis_v1.desktop.decision_record` | Resta il posto della decisione. Il telefono non lo chiama. Una proposta resta PENDING finché il proprietario non conferma sul computer |
| `jarvis_v1.awareness.knowledge_bridge` | Non collegato. I 249 percorsi restano non concessi |
| Gateway desktop `127.0.0.1:8765` | Non importato, non in proxy, non citato nel bundle della pagina |
| `orchestrator_v1.core.ledger.EventLedger` | Esiste già. Questo prototipo non apre `ledger.jsonl` |
| Coda su disco | Nel sistema reale è assente. La fixture marca `queue` offline e `ledger` UNKNOWN |

## Identificativi

JV-01 fino a JV-28 sono già usati dai test desktop, dal dispatch sintetico e dalle wave. JV-29 è libero. Questo prototipo lo usa come nome dei test `test_jv_mobile_v1.py` e non lo inserisce nelle 70 attività.

## Non duplicato

Nessuna tabella nuova, nessun token nuovo persistito, nessun dispatcher avviato, nessuna finestra desktop modificata.
