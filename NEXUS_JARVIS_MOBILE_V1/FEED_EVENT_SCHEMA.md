# Schema eventi del feed

Versione 1. Il parser è `jarvis_v1.mobile.schema.parse_event`.

## Campi

| Campo | Regola |
|---|---|
| `event_id` | Identità usata per la deduplica |
| `schema_version` | Deve essere 1 |
| `event_type` | `project_status`, `agent`, `task`, `decision`, `notification`, `report`, `opportunity` |
| `project_id` | Identificativo di progetto già usato dalle card |
| `task_id`, `run_id` | Facoltativi |
| `source_id`, `source_version` | Provenienza |
| `occurred_at` | Quando l'evento è accaduto. Obbligatorio |
| `observed_at` | Quando una fonte lo ha osservato. Non sostituisce `occurred_at` |
| `title`, `summary` | Testo mostrato al proprietario |
| `status` | Uno stato di `STATES`, oppure UNKNOWN, OFFLINE, STALE, PROPOSED |
| `severity` | `critical`, `high`, `normal`, `info` |
| `evidence_level` | `real`, `synthetic`, `partial`, `unverified` |
| `evidence_ref` | Riferimento della prova, non un percorso dell'archivio |
| `requires_user_action` | True se il proprietario deve decidere |
| `action_type` | `proposal` o `none`. `approve`, `execute` e `write` sono rifiutati |
| `permissions_scope` | Lista. `write`, `approve` e `execute` sono rifiutati |
| `is_stale` | True se la fonte lo dichiara, o se `observed_at` è più vecchio di 48 ore |

## Rifiuti

- `received_at` senza `occurred_at` solleva `OCCURRED_AT_REQUIRED`.
- Un agente con stato COMPLETED e evidenza diversa da `real` resta `agent_claim_only`. Non diventa un completamento verificato.
- Titolo, sintesi, riferimento, progetto o limite che contengono `8765` o `vault` sono rifiutati prima di entrare nella card.

## Presentazione

`display_status` è lo stato della card dopo la proiezione:

- OFFLINE se nessuna fonte rimasta per quell'evento è online e almeno una è offline.
- UNKNOWN se le fonti note non sono osservabili.
- STALE se l'osservazione supera 48 ore o la fonte marca il dato vecchio.
- Altrimenti lo stato originale.

Se fra le fonti duplicate una è online, la card usa quella osservazione. L'identità offline resta in `source_ids`.
