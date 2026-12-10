# NEXUS Phase 5D — Offline Shadow Decision Engine (prototipo minimo)

Stato: **PROTOTIPO COMPLETATO, 17/17 test offline PASS**. Nessun collegamento
all'EA, a MT5, a un account, alla coda comandi o al registro canonico.
Nessuna promozione di strategie. Fase successiva non avviata.

## 0. Perimetro e sicurezza

- Lavoro svolto interamente nel worktree isolato
  `worktree-phase5a-p0-safety-tests` (base `origin/main`,
  `a650ee6ae44a4508b0a70a41806aad509e122a16`), senza toccare il branch
  Cursor né altri worktree.
- Nessun file MQL5 operativo modificato. Nessun accesso a MT5, account,
  broker o credenziali: l'intero prototipo è Python puro, eseguito offline
  su fixture locali.
- Nessun `OrderSend`, nessun trade executor, nessun collegamento alla
  command queue o al bridge. Verificato sia per lettura diretta del codice
  sia con un test automatico di scansione statica (§5, test 10).
- Nessuna modifica al registro canonico (`contracts/strategy-registry.json`
  è letto, mai scritto). Nessun merge, nessun push. Nessun uso di holdout
  sigillati (H006 true holdout e split protetti non sono stati toccati).

## 1. File creati

Tutti nuovi, nessun file esistente modificato salvo le due correzioni di
formulazione in docstring descritte in fondo a questa sezione.

```
server/research_scripts/phase5d_shadow_engine_v1/__init__.py
server/research_scripts/phase5d_shadow_engine_v1/contract.py
server/research_scripts/phase5d_shadow_engine_v1/arbiter.py
server/research_scripts/phase5d_shadow_engine_v1/registry_lookup.py
server/research_scripts/phase5d_shadow_engine_v1/shadow_mode.py
server/research_scripts/phase5d_shadow_engine_v1/fixtures/baseline_events_v1.json
server/tests/test_phase5d_shadow_engine_v1.py
docs/PHASE5D_OFFLINE_SHADOW_ENGINE.md   (questo file)
```

Nota di trasparenza: durante la prima esecuzione dei test, due docstring
(`__init__.py`, `shadow_mode.py`) contenevano le parole "OrderSend" e
"subprocess" a scopo puramente descrittivo ("questo modulo non ha X"). Il
test di assenza-capacità-di-esecuzione (§5, test 10) le ha correttamente
segnalate come falsi positivi testuali. Sono state riformulate
("order-sending capability", "child-process") invece di indebolire il
test — l'unica modifica a scopo "far passare un test" applicata in questa
fase, e riguarda solo commenti, non logica.

## 2. Riuso dei componenti esistenti (nessuna infrastruttura parallela)

| Componente riusato | Dove | Come |
|---|---|---|
| `contracts/strategy-registry.json` + `strategy-registry.schema.json` | `registry_lookup.py` | Fonte di verità **unica** per lo stato di autorizzazione per-strategia. Lo status canonico (`ACTIVE`, `EXPERIMENTAL`, `SHADOW_ONLY`, `RESEARCH_ONLY`, `DEPRECATED`, `DISABLED`) non è ridefinito: viene solo mappato su tre bucket di arbitraggio (`AUTHORIZED_EXECUTABLE` solo per `ACTIVE`, `OBSERVATION_ONLY` per tutto il resto noto, `ORPHAN_STRATEGY` per un `strategy_id` assente dal registro). Verificato con un test dedicato che ri-parsa il JSON indipendentemente e confronta (§5, test 8b). |
| `server/research_read_model.py` (`ResearchCatalog`) | pattern riusato in `contract.py` | Lo schema di provenance (`source_file`/`source_hash`/versione, entità con `relations`/`limitations`/`uncertainty`) ha ispirato direttamente il campo `generator` del `DecisionEvent` (hash SHA-256 reale dei file sorgente, non dichiarato a mano) e la disciplina "non considerare un dato presente se non è stato verificato". |
| `server/ledger_analytics.py` | pattern riusato in `contract.py`/`shadow_mode.py` | La distinzione esplicita `DERIVED_ANALYTICS` vs `LEGACY_UNVERIFIED` e l'uso di un `event_kind`/provenienza immutabile per riga hanno ispirato `event_kind="SHADOW_HYPOTHETICAL"` (costante, mai sovrascrivibile) e l'append-only log con catena di hash. |
| `server/research_scripts/research_intelligence_v1/authorization.py` | pattern riusato in `arbiter.py` | Logica *fail-closed*: un `kind`/stato sconosciuto non diventa mai permissivo di default, un controllo può solo rendere il risultato più restrittivo, mai più permissivo. Lo stesso principio guida `arbiter.arbitrate()`: una strategia non trovata nel registro, un dato marcato `INVALID`, o un valore di lato non riconosciuto producono sempre `NO_TRADE`/`WAIT`, mai `BUY`/`SELL`. |
| Pattern "parse, don't execute" (già usato per gli harness MQL5 di Fase 5B/5C) | `server/tests/test_phase5d_shadow_engine_v1.py`, test 3b/10 | Verifica l'assenza di capacità pericolose leggendo il testo sorgente, non eseguendolo — stessa tecnica, dominio diverso (Python invece di MQL5). |

### Nota su "Contratti delle Fasi 3 e 4C"

Non ho trovato in questo worktree/branch un artefatto chiamato
esplicitamente "contratto Fase 3" o "contratto Fase 4C" riconducibile a un
motore decisionale (ho cercato `BUY_SELL`, `NO_TRADE`, `decision_contract`,
`arbiter`, `handoff_claude_A1` — nessun risultato nel clone condiviso né in
questo worktree). Ho trovato invece:
- `vault/01-Trading/NEXUS - Phase 3 Semantic and Registry Correction.md`,
  che riguarda la semantica di `strategy-registry.json` (entry price,
  source-of-truth del registro) — **riusato indirettamente**, perché è lo
  stesso registro che `registry_lookup.py` legge.
- I contratti del masterplan Jarvis V4.1 (Workflow Definition/Run State,
  Department Result Packet, Visual Workflow State, Independent Review V1) —
  non direttamente applicabili a un evento decisionale per-simbolo/per-tick,
  ma coerenti nello spirito (schema versionato, stato esplicito, nessuna
  inferenza nascosta).

Per onestà (stessa disciplina delle Fasi 5B/5C: non dichiarare verificato
ciò che non lo è), **non ho inventato un confronto con un documento che non
ho trovato**. Se "Fase 3"/"Fase 4C" indicano un artefatto preciso non
presente in questo worktree, va segnalato per un confronto esplicito nella
Fase 5E.

## 3. Contratto implementato — `DecisionEvent` (schema v1)

Campo per campo, in `contract.py`:

| Campo brief | Campo contratto | Note |
|---|---|---|
| ID evento | `event_id` | `"EVT-" + sha256(...)[:24]`, derivato deterministicamente da generatore+timestamp causale+simbolo+timeframe+azioni candidate+qualità dati. Mai un UUID casuale: stesso input → stesso id (test 2). |
| Codice generatore e relativo hash | `generator` | `{"files": {nome: sha256_reale}, "combined_sha256": ..., "package_path": ...}` — hash ricalcolato dal file su disco a ogni build, mai dichiarato a mano (test 8a). |
| Timestamp causale | `causal_timestamp` | Preso **solo** dal fixture di input. Nessuna chiamata a `datetime.now()`/`time.time()` in tutto il pacchetto (grep statico, test 3b). |
| Simbolo e timeframe | `symbol`, `timeframe` | — |
| Stato del mercato | `market_state` | Dizionario libero dal fixture; `"UNKNOWN"` se la chiave è assente. |
| Condizioni osservate | `observed_conditions` | Idem. |
| Scenari alternativi | `alternative_scenarios` | Idem. |
| Invalidazioni | `invalidations` (a livello evento) + `invalidated`/`invalidation_reason` per azione candidata | Risponde direttamente alla domanda-obiettivo "quali condizioni invalidano uno scenario?". |
| Evidenze disponibili | `available_evidence` (evento) + per azione candidata | Una lista **vuota ma presente** significa "verificato, nessuna evidenza"; una chiave **assente** significa "non verificato" → `"UNKNOWN"`. Le due cose non vengono mai confuse (test 4a/4b). |
| Stato di calibrazione | `calibration_status` | Stringa libera (es. `"E1"`/`"E2"`/`"UNKNOWN"`), mai un numero inventato. Non esiste nel codice nessuna probabilità sintetizzata. |
| Azioni candidate | `candidate_actions: tuple[CandidateAction, ...]` | Ogni azione porta il proprio `authorization_status` (derivato dal registro reale) e `authorization_source` (puntatore esplicito a quale voce del registro l'ha determinato). |
| Decisione ipotetica | `hypothetical_decision` | Uno tra `BUY`/`SELL`/`WAIT`/`NO_TRADE`. |
| Motivo di WAIT/NO_TRADE | `decision_reason` | Sempre popolato (anche per BUY/SELL), codice simbolico esplicito (es. `BUY_SELL_CONFLICT`, `INSUFFICIENT_EVIDENCE`, `ORPHAN_STRATEGIES_ONLY`). |
| Stato di autorizzazione | `authorization_status` (evento) | Riassume la situazione complessiva (`EXECUTABLE_CANDIDATES_PRESENT`, `OBSERVATION_ONLY`, `ORPHAN_STRATEGIES_ONLY`, `NO_CANDIDATES_DATA_UNKNOWN`, `NO_CANDIDATES_CONFIRMED_EMPTY`, `BLOCKED_INVALID_DATA`). |

`event_kind` è sempre `"SHADOW_HYPOTHETICAL"` — costante di modulo, non un
parametro che un chiamante può sovrascrivere, per garantire che un evento
shadow non possa mai essere scambiato per un trade realmente osservato.

## 4. Arbitro offline — `arbiter.py`

Logica puramente categoriale, **nessuna soglia numerica ottimizzata**:

1. `data_quality == "INVALID"` → sempre `NO_TRADE` (`INVALID_DATA`),
   indipendentemente dal lato proposto.
2. Nessuna azione candidata → `NO_TRADE`, con distinzione esplicita tra
   "il campo non c'era" (`CANDIDATE_ACTIONS_FIELD_ABSENT_UNKNOWN`) e "il
   campo c'era ed era vuoto" (`NO_CANDIDATE_ACTIONS_CONFIRMED_EMPTY`).
3. Se **tutte** le azioni candidate puntano a `strategy_id` non presenti nel
   registro → `NO_TRADE` (`ORPHAN_STRATEGIES_ONLY`) — le strategie orfane
   sono registrate nell'evento per osservazione ma non possono mai guidare
   una decisione.
4. Tra le azioni non orfane, solo quelle con stato `AUTHORIZED_EXECUTABLE`
   (cioè `ACTIVE` nel registro) e non invalidate entrano nell'arbitraggio
   eseguibile. Se non ce n'è nessuna → `WAIT`
   (`ALL_CANDIDATES_OBSERVATION_ONLY` o `ALL_EXECUTABLE_CANDIDATES_INVALIDATED`)
   — le strategie non autorizzate restano osservabili nel laboratorio di
   ricerca ma non possono mai forzare un `BUY`/`SELL`.
5. Tra le azioni eseguibili, solo quelle con `available_evidence` non vuota
   contano. Se nessuna ha evidenza → `WAIT` (`INSUFFICIENT_EVIDENCE`).
6. Tra le azioni eseguibili-con-evidenza: un solo lato → quel lato; entrambi
   i lati → `WAIT` (`BUY_SELL_CONFLICT`); un valore di lato non riconosciuto
   → `NO_TRADE` (fail-closed, mai una supposizione).

## 5. Shadow Mode — `shadow_mode.py`

- `process_fixtures(fixtures, registry_status)`: funzione pura, un
  `DecisionEvent` per fixture. Nessun I/O oltre a quello già fatto dal
  chiamante per leggere il registro.
- `append_chain(events, log_path)`: scrive in modalità `"a"` (append-only)
  **mai** `"w"`/`"r+"`; ogni riga porta `prev_hash` (hash della riga
  precedente) e `record_hash` (hash di sé stessa) — una catena verificabile.
- `verify_chain(log_path)`: ricalcola l'intera catena; qualunque riga
  modificata, riordinata, inserita o rimossa rompe la verifica (test 9b).
- Nessuna lettura di `trade_events`, di alcun database SQLite o di
  qualunque campo "futuro" dell'input (`future_outcome`, `actual_pnl`, ecc.
  sono ignorati per costruzione: `contract.build_event` legge solo una
  whitelist di chiavi — test 3c lo dimostra iniettando campi avvelenati e
  verificando che l'evento risultante sia identico).
- Baseline immutabile: `fixtures/baseline_events_v1.json` (7 casi sintetici,
  dichiarati tali nel file stesso) con hash SHA-256 fissato nel test
  (`7646a8d06b842c7ed902e3682aba5b2289ef5d039a348c693e1c42fa50810074`) — una
  modifica silenziosa del fixture rompe il test.

## 6. Test eseguiti — risultati

`python3 -m pytest server/tests/test_phase5d_shadow_engine_v1.py -v`
→ **17 passed, 0 failed** (eseguito in questa sessione, log completo sopra
in questa conversazione).

| # | Categoria richiesta | Test | Esito |
|---|---|---|---|
| 1 | Schema e serializzazione | `test_1_schema_and_serialization` | PASS |
| 2 | Determinismo | `test_2_determinism_same_input_same_output` | PASS |
| 3 | Causalità | `test_3a_*`, `test_3b_*`, `test_3c_*` | PASS (3/3) |
| 4 | Dati mancanti | `test_4a_*`, `test_4b_*` | PASS (2/2) |
| 5 | Conflitto BUY/SELL | `test_5_buy_sell_conflict_forces_wait` | PASS |
| 6 | Strategie orfane | `test_6_*`, `test_6b_*` | PASS (2/2) |
| 7 | WAIT e NO_TRADE | `test_7_wait_and_no_trade_are_both_written_to_the_shadow_log` | PASS |
| 8 | Provenienza e hash | `test_8a_*`, `test_8b_*` | PASS (2/2) |
| 9 | Baseline immutabile | `test_9_*`, `test_9b_*` | PASS (2/2) |
| 10 | Assenza di capacità di esecuzione | `test_10_*`, `test_10b_*` | PASS (2/2) |

Collezione completa della test-suite del backend (`server/tests/`, 1563 test
in totale) verificata senza errori di raccolta dopo l'aggiunta di questo
file — nessuna regressione introdotta su test esistenti (non tutti i 1563
sono stati eseguiti in questa sessione, solo raccolti, per restare dentro il
perimetro "solo Fase 5D" senza side-effect su suite non pertinenti).

## 7. Limiti del prototipo

- È un **prototipo minimo**: copre solo gli scenari esplicitamente richiesti
  dal brief. Non copre, ad esempio, eventi multi-simbolo correlati,
  gerarchie di invalidazione annidate, o un vero motore di scenario-tree.
- `calibration_status` e `available_evidence` sono stringhe libere prese
  dal fixture: il prototipo non valida che una stringa di evidenza
  corrisponda a un'entità reale in `ResearchCatalog`/`strategy-registry` —
  sarebbe un arricchimento naturale ma non richiesto da questa fase.
- Il fixture di baseline è scritto a mano (7 casi), non generato da dati di
  mercato reali: è sufficiente per provare il contratto e l'arbitro, non
  per misurare quante decisioni "reali" risulterebbero WAIT/NO_TRADE su uno
  storico vero.
- La catena di hash protegge l'integrità di un singolo file di log locale;
  non è un ledger distribuito e non sostituisce `trade_events` per i trade
  realmente eseguiti (che restano l'unica fonte di verità operativa).
- Nessuna interfaccia di interrogazione (CLI/API) è stata costruita: i
  moduli sono pensati per essere importati ed eseguiti da test o da uno
  script offline, non da un servizio esposto.

## 8. Collegamento previsto con Jarvis

Per ora **nessun collegamento è stato implementato**, per esplicito divieto
del brief. Il percorso naturale, se e quando autorizzato in una fase
successiva, è lo stesso già adottato per il contesto vault read-only di
Jarvis/Mistral (Fase 4 del programma Masterplan): Jarvis leggerebbe il log
JSONL della shadow mode come contesto di sola lettura (stesso pattern
"read-only reference", mai scrittura), senza che il motore ne risulti
influenzato. Nessuna scrittura di Jarvis verso `candidate_actions` o verso
l'arbitro sarebbe permessa: il flusso resterebbe strettamente
osservatore→log, mai log→esecuzione.

## 9. Differenze rispetto alla specifica Fase 3

Vedi §2 "Nota su Contratti delle Fasi 3 e 4C": non è stato possibile
individuare in questo worktree un documento di contratto Fase 3 specifico
per un motore decisionale condizionale da cui misurare uno scostamento
puntuale. L'unico artefatto "Fase 3" trovato e verificato riguarda la
semantica del registro strategie, già riusato come fonte di autorizzazione
(§2). Se esiste un documento Fase 3 differente non presente in questo
worktree, va fornito per un confronto esplicito.

## 10. Condizioni per una futura integrazione

Prima di qualunque passo oltre l'osservazione pura (es. esposizione a
Jarvis in sola lettura, estensione a fixture derivate da storico reale,
collegamento — mai diretto — a un flusso di revisione umana):

1. Autorizzazione esplicita dell'utente per ciascun nuovo collegamento
   (nessuna promozione automatica di questa fase).
2. Un fixture set derivato da dati storici reali (non sintetico), con
   provenienza tracciata come `ResearchCatalog` già fa per H006.
3. Una revisione indipendente (Codex/Scalper) dell'arbitro prima che le sue
   uscite vengano usate per qualunque decisione umana reale, non solo per
   osservazione.
4. Nessuna modifica di questa fase deve mai abilitare una scrittura verso
   `strategy-registry.json`, `trade_events`, la coda comandi o l'EA: questi
   restano, per costruzione, fuori dal raggio d'azione del motore shadow.

---

**Stop obbligatorio rispettato**: nessun collegamento all'EA, nessun test
live/demo, nessun collegamento alla coda comandi, nessuna promozione di
strategie, Fase 5E non avviata automaticamente.
