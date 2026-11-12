# Fonte autorevole dei rapporti

Il lettore awareness non crea un nuovo sistema di missioni. Riusa il confine già esistente di `server/orchestrator_v1/runtime_state/`, fuori dagli alberi dei rapporti.

## Registro

Percorso unico, in sola lettura per awareness:

`server/orchestrator_v1/runtime_state/report_attestation_v1.json`

Forma:

```json
{
  "registry": "report_attestation_v1",
  "records": [
    {
      "mission_id": "CC",
      "revision": 3,
      "content_sha256": "<64 hex minuscoli>",
      "attested_state": "REPORTED",
      "source": "NEXUS_CC01_INTEGRATION/CONTROL_CENTER_INTEGRATION_ARCHITECTURE.md"
    }
  ]
}
```

`source` può mancare. Se c’è, è un percorso relativo, senza `..`, senza unità e senza slash iniziale.

## Chi scrive

Lo scrive l’operatore locale, oppure un processo dell’orchestratore che non sia il lettore awareness. `load_registry` e le skill non aprono il file in scrittura. Questo commit non deposita un registro che attesti i documenti CC reali del repository: finché il file manca, quei rapporti restano `LAST_KNOWN`.

## Chi verifica

Verifica il lettore awareness, al momento della lettura. Una riga attesta un documento solo se tutte queste condizioni sono vere:

1. `content_sha256` è uguale allo SHA-256 dei byte appena restituiti dal reader.
2. `source` è assente, oppure è uguale al percorso relativo appena letto.
3. La riga ha superato la validazione: `mission_id` è un token `[A-Za-z0-9_.:-]{1,64}`, `revision` è un intero o una stringa di cifre (un booleano è rifiutato), `attested_state` è `[A-Z_]{1,32}`.

Più di una riga valida sullo stesso hash e sullo stesso percorso rende la provenienza `unknown` e il limite `REGISTRY_AMBIGUOUS`. Le righe non valide si scartano. Il loro testo non diventa un’istruzione.

## Confine di fiducia

Il registro sta fuori da `NEXUS_JV06_LOCAL_CHAT`, `NEXUS_JV07_LOCAL_CHAT`, `NEXUS_CC00_DISCOVERY` e `NEXUS_CC01_INTEGRATION`. Il corpo di un rapporto non può aggiornare il registro. L’allowlist del sandbox guadagna solo questo percorso relativo. Il suffisso `.json` era già ammesso.

Il ledger degli eventi non è questa fonte. È JSONL append-only, validato su un altro schema, e il suo costruttore crea la directory. Non contiene hash di documenti e awareness non lo istanzia. La coda dei task resta l’autorità dello stato `TASK_*`. Un `Stato:` scritto nel markdown non entra in quel confronto.

## Provenienza

| Valore | Significato |
|---|---|
| `attested` | Unica riga del registro legata ai byte appena letti |
| `declared` | Il file contiene `mission_id`, `revision`, `provenance`, `attested_state` o una riga `Stato:`, e il registro non conferma quei byte |
| `unknown` | Nessuna dichiarazione e nessuna riga, oppure più righe sullo stesso hash |

`mission_id`, `revision`, `attested_state` e `state` del documento arrivano dalla riga del registro. Le stesse chiavi lette nel file restano `declared_*` e non entrano nel prompt.

## Esiti

- `AVAILABLE`: una sola missione attestata, con revisioni univoche. Vince la revisione intera più alta di quella missione.
- `CONFLICT` e `HASH_CONFLICT`: la stessa missione e la stessa revisione, attestate o solo dichiarate, hanno hash diversi. `selected` resta vuoto.
- Due missioni attestate distinte: `LAST_KNOWN` e `REVISION_ORDER_NOT_ATTESTED`. Nessuna delle due viene scelta.
- File di registro assente, con rapporti letti: `LAST_KNOWN` e `REGISTRY_ABSENT`.
- JSON illeggibile o forma diversa da `{records: [...]}`: `LAST_KNOWN` e `REGISTRY_UNREADABLE`.
- Timeout sulla lettura del registro: `UNAVAILABLE` e `SOURCE_TIMEOUT`.

`AVAILABLE` richiede la selezione attestata. Una dichiarazione interna al rapporto non basta.
