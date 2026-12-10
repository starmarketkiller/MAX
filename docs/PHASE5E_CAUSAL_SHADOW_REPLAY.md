# NEXUS Phase 5E — Causal Shadow Replay & Decision Quality Validation

Stato: **VALIDAZIONE TECNICA COMPLETATA, 22/22 test offline PASS** (più i 17
test di Fase 5D ri-eseguiti con successo = 39/39 complessivi). Nessun
collegamento all'EA, a Jarvis, alla coda comandi. Nessun nuovo filtro
abilitato. Fase 5F non avviata.

**Raccomandazione: GO** per la sola prosecuzione dello sviluppo offline
(vedi §10). GO non autorizza alcuna esecuzione di trade, reale o demo.

## 0. Preflight e isolamento

- HEAD del worktree confermato invariato rispetto alla Fase 5D:
  `a650ee6ae44a4508b0a70a41806aad509e122a16` (= `origin/main`).
- Branch Cursor verificato in sola lettura via `git ls-remote`:
  `bdab7e47efd79eae14245c9c0a3d657c6e4b6ae7`, non toccato, non effettuato
  checkout.
- `git status` prima e dopo questa fase mostra solo file nuovi, non
  tracciati: tutte le Fasi 5A–5D sono preservate byte-per-byte (i 17 test
  di Fase 5D sono stati ri-eseguiti, non modificati — vedi §1).
- Nessun file MQL5/EA/protezione/registro canonico toccato. Nessun accesso
  a MT5, broker, account, coda comandi. Nessun uso dell'holdout sigillato
  H006 (verificato sia a livello di date-range sia con una scansione
  statica del codice — §5, test `test_b11_*`).
- Nessun commit, push o merge in questa sessione.

## 1. Audit Fase 5D (prima di aggiungere funzionalità)

Tutti i controlli richiesti dalla missione sono stati eseguiti e
verbalizzati come test automatici in
`server/tests/test_phase5e_causal_shadow_replay_v1.py` (gruppo "A"):

| Controllo richiesto | Esito | Test |
|---|---|---|
| Tutti i 17 test esistenti | **17/17 PASS**, ri-eseguiti via subprocess da dentro la nuova suite (non solo richiamati a memoria) | `test_a1_all_17_phase5d_tests_still_pass` |
| Schema, serializzazione, compatibilità | Invariati: `schema_version=1`, stesso set di chiavi, round-trip JSON corretto anche su un fixture minimo nuovo | `test_a2_schema_and_serialization_unchanged` |
| Hash del generatore effettivamente riproducibili | Ricalcolati **indipendentemente** (nuovo `hashlib`, non il codice di `contract.py`) e confrontati — identici | `test_a3_generator_hash_independently_reproducible` |
| Hash di integrità vs garanzie di autenticità | Vedi nota sotto | `test_a4_integrity_hash_is_not_an_authenticity_guarantee` |
| Dipendenze esecutive indirette | Nessuna: gli unici import nei 4 moduli sono standard-library (`hashlib`, `json`, `dataclasses`, `pathlib`, `typing`, `__future__`) più import interni al pacchetto | `test_a5_no_indirect_executive_dependencies` |
| Confronto con documentazione Fasi 3/4C | Nessun artefatto trovato (riconfermato, non reinventato) | `test_a6_no_phase3_or_phase4c_decision_contract_doc_found` |

**Nota su hash di integrità vs autenticità** (risposta diretta alla
richiesta della missione, non solo un test): un hash SHA-256 che combacia
dimostra esclusivamente che *questi byte esatti* producono *questo digest
esatto* — rilevamento di manomissione/modifica, nulla di più. Non dimostra
chi ha scritto il file, se la logica è corretta, se è stato revisionato, o
se è davvero il file "canonico" piuttosto che una copia byte-identica
prodotta da chiunque altrove. L'autenticità (provenienza, autorialità,
revisione) richiede un meccanismo diverso — storia git, commit firmati,
revisione indipendente — mai l'hash da solo. Questa distinzione è ora
esplicita nel codice (`test_a4_*`) e qui, non solo implicita.

## 2. Replay causale — provenienza della sorgente storica

**Dataset**: `MARKET_STATE_V1_436265d450475aaa` — XAUUSD H4, OHLC BID da
tick Dukascopy, 2019-02-03T20:00Z → 2022-02-03T20:00Z (bar-open; l'ultima
barra usata chiude alle 2022-02-04T00:00Z), 4808 barre utilizzate su 4809
disponibili (la 4809ª esclusa per margine di sicurezza, vedi sotto).

- File: `server/research_datasets/market_state_v1/xauusd_h4_bars.csv` +
  `market_state_dataset_v1.csv`.
- `validation_integrity: DISCOVERY_REUSE` (dichiarato esplicitamente nel
  `manifest.json` del dataset) — **non è l'holdout sigillato**. L'holdout
  vero (`DATASET-P6-H006-HOLDOUT-20220204-20230203`, cartella `phase6/`)
  copre il periodo **successivo** e disgiunto 2022-02-04→2023-02-03 e non è
  mai letto da questo codice (verificato sia logicamente — confronto date —
  sia con una scansione statica del sorgente per path letterali).
- Hash SHA-256 di entrambi i CSV verificati e combacianti con
  `dataset_version_v1.json`/`manifest.json`:
  `xauusd_h4_bars.csv` = `4f4a248d...f7ebcb`,
  `market_state_dataset_v1.csv` = `886c4834...1df17` (hash completi nel
  codice, `dataset.py::PINNED_SHA256`).
- **Margine di sicurezza sulla barra di confine**: l'ultima barra
  disponibile (open 2022-02-03T20:00Z) chiude esattamente
  2022-02-04T00:00Z — il primo istante dell'holdout. Per evitare qualunque
  ambiguità di confine, questa barra è stata **esclusa** dal replay
  (`dataset.LAST_SAFE_BAR_EPOCH_EXCLUSIVE`), non discussa caso per caso.
- Garanzia causale del dataset (non costruita qui, ereditata e verificata):
  `server/research_scripts/phase5_5/leakage_guard_report_v1.json` →
  `overall_verdict: LEAKAGE_GUARD_PASS`, 0 finding critici. Lo schema
  (`vault/01-Trading/_phase4_artifacts/phase5_market_state_dataset_schema.md`)
  dichiara esplicitamente: "ogni `.rolling()` è trailing ... nessuna
  feature usa barre successive a quella di osservazione".

## 3. Componenti riutilizzati (nessuna infrastruttura parallela)

| Componente | Riuso |
|---|---|
| `phase5d_shadow_engine_v1.contract/arbiter/registry_lookup/shadow_mode` | Invariati, non modificati. Il replay li chiama, non li reimplementa. |
| `contracts/strategy-registry.json` | Stessa fonte di autorizzazione della Fase 5D — nessuna nuova logica di autorizzazione. |
| `market_state_dataset_v1.csv` colonne causali | Usate per il contesto (`close`, `atr`, `session`, `hour_utc`, `day_of_week`); **non** per il segnale di breakout (vedi nota di trasparenza in §4). |
| `server.research_read_model.H006_DATASET_ID` | Importato (non ridefinito) per verificare programmaticamente che il replay non si avvicini mai all'holdout. |
| Pattern "parse, don't execute" (Fasi 5B/5C/5D) | Riapplicato a `phase5e_causal_replay_v1/*.py` per il test di assenza di capacità esecutiva. |

## 4. Progettazione della baseline — nota di trasparenza

La missione richiede un confronto "A. Decisione originale della strategia
vs B. Shadow Mode". In questo ambiente offline **non esiste un log storico
di decisioni per-barra di una strategia realmente registrata, allineato a
questo stesso periodo 2019–2022**: l'unico file di trade reali trovato
(`results/strategy_foundry_phase3/volbrk_fast_structural_6mo_trades_POST_correction.csv`)
usa un altro simbolo/scala di prezzo e date di Tester non calendariali —
non allineabile senza fabbricare una corrispondenza. Questo è dichiarato
qui esplicitamente invece di essere nascosto o inventato.

Per rendere comunque possibile una validazione reale e non banale del
motore su dati reali, la "decisione originale" (Baseline) è definita come
l'uscita di **una regola sintetica, fissa, pre-registrata**:

```
Donchian(20) breakout, calcolato SOLO su barre strettamente precedenti:
  BUY  se close[i] > max(close[i-20..i-1])
  SELL se close[i] < min(close[i-20..i-1])
```

- `strategy_id = "REPLAY_SYNTHETIC_RANGE_BREAKOUT_V1"` — **deliberatamente
  assente** da `strategy-registry.json`. Non è una strategia NEXUS reale e
  non è presentata come tale in nessun punto di questo documento.
- N=20 non è stato scelto guardando i risultati: è lo stesso lookback già
  congelato per le feature di questo stesso dataset
  (`dist_from_rolling_high/low_atr`, `position_in_rolling_range`, vedi
  schema in §2).
- **Tentativo precedente, scartato per onestà**: la prima versione di
  questa regola provava a riusare direttamente le colonne
  `dist_from_rolling_high_atr`/`dist_from_rolling_low_atr` già presenti nel
  dataset. L'ispezione diretta di tutte le 4790 righe non-warmup ha
  mostrato che quella finestra rolling include la barra corrente, quindi
  quelle colonne sono per costruzione `<=0`/`>=0` sempre — la regola
  avrebbe prodotto **zero segnali in tre anni**. Risultato nullo misurato
  prima di scrivere il report, non nascosto. La regola finale calcola
  quindi la propria finestra, strettamente precedente, direttamente dai
  `close` grezzi — nessun indicatore reimplementato, solo `max()`/`min()`.
- Poiché `strategy_id` è intenzionalmente non registrato, **ogni** evento
  con segnale attraversa il gate di autorizzazione e risulta
  `ORPHAN_STRATEGIES_ONLY` in Shadow Mode. Questo è il comportamento
  corretto e atteso, non un bug: valida che il gate regga su scala reale
  (4808 barre), non che questa regola abbia un vantaggio reale.

## 5. Eventi analizzati

- **4808 eventi** totali, uno per barra, ordine cronologico stretto
  (verificato, non assunto).
- `causal_timestamp` = **chiusura** della barra (apertura + 4h), mai
  l'apertura: i dati di quella barra sono conoscibili solo a chiusura
  avvenuta.
- Copertura causale: 4788/4808 (99,58%) con storia sufficiente per la
  finestra N=20; 20/4808 (0,42%, le prime barre) dichiarate
  `INSUFFICIENT_DATA` per warmup strutturale, non per dato corrotto.

## 6. Test eseguiti e risultati

`python3 -m pytest server/tests/test_phase5e_causal_shadow_replay_v1.py -v`
→ **22 passed, 0 failed** (log completo in questa sessione). Più
`test_phase5d_shadow_engine_v1.py` ri-eseguito: **17 passed**.

| Categoria richiesta (§5 brief) | Test | Esito |
|---|---|---|
| Determinismo del replay | `test_b1_*`, `test_b1b_*` (anche su 300 barre reali) | PASS |
| Invarianza campi futuri | `test_b2_*` | PASS |
| Duplicazione eventi | `test_b3_*` (rifiutata con `ReplayOrderError`) | PASS |
| Barre fuori ordine | `test_b4_*` (rifiutata) | PASS |
| Timestamp e timezone | `test_b5_*` (timestamp naive rifiutato) | PASS |
| Input incompleti | `test_b6_*` (`close` mancante → `data_quality=INVALID`) | PASS |
| Strategie non autorizzate | `test_b7_*`, `test_b7b_*` (su tutti i 1036 eventi con segnale reale) | PASS |
| Integrità del log | `test_b8_*` (1000 eventi reali, manomissione rilevata) | PASS |
| Separazione dall'esecuzione | `test_b9_*` (scansione statica) | PASS |
| Baseline immutabile | `test_b10_*`, `test_b10b_*` (hash dataset + parametri pinnati) | PASS |
| **Controllo esplicito anti-holdout sigillato** | `test_b11_*`, `test_b11b_*` | PASS |
| Coerenza matrice baseline↔Shadow | `test_matrix_*` | PASS |

Collezione completa `server/tests/`: **1585 test** raccolti senza errori
(1563 pre-esistenti + 22 nuovi), nessuna regressione introdotta.

## 7. Matrice Baseline vs Shadow (dati reali, 4808 eventi)

| Baseline (regola sintetica, pre-gate) | n | Shadow Mode (post-gate) | n | Motivazione della differenza |
|---|---|---|---|---|
| BUY | 620 | NO_TRADE | 620 | `ORPHAN_STRATEGIES_ONLY` — strategia sintetica non registrata |
| SELL | 416 | NO_TRADE | 416 | `ORPHAN_STRATEGIES_ONLY` — idem |
| BOTH (bar che rompe sia l'alto che il basso) | 0 | — | 0 | Mai osservato nei dati reali (misurato, non assunto) |
| NONE (dentro il range) | 3752 | NO_TRADE | 3752 | `NO_CANDIDATE_ACTIONS_CONFIRMED_EMPTY` — accordo, nessuna differenza |
| INSUFFICIENT_HISTORY (warmup) | 20 | NO_TRADE | 20 | `INVALID_DATA` — accordo di fatto (nessuna decisione era possibile) |

- **Conflitti BUY/SELL rilevati**: 0 (nessuna barra ha mai rotto entrambi
  gli estremi contemporaneamente in questo dataset).
- **Differenze reali rispetto alla baseline**: 1036/4808 (21,6%) — tutte e
  solo le barre dove la regola sintetica proponeva una direzione e il gate
  di autorizzazione l'ha bloccata. **Questa non è classificata come un
  miglioramento**: non esiste alcuna dimostrazione statistica che bloccare
  questi 1036 segnali abbia migliorato un risultato economico, perché (a)
  la regola non è una strategia validata e (b) nessun prezzo di
  esecuzione, costo o esito è stato calcolato (§8).
- BUY/SELL/WAIT/NO_TRADE valutate sullo **stesso insieme di opportunità**
  (le 4808 barre reali), distinguendo esplicitamente le 1036 "osservate con
  segnale" dalle 3772 "osservate senza segnale/senza storia sufficiente" —
  nessun sottoinsieme filtrato dopo il fatto.

## 8. Qualità delle decisioni

- **Correttezza tecnica**: alta confidenza. Determinismo, causalità,
  gestione dati mancanti, rifiuto di duplicati/fuori-ordine, integrità del
  log e separazione dall'esecuzione sono tutti verificati da test che
  passano su dati reali a scala (migliaia di eventi), non solo su fixture
  sintetiche a mano.
- **Qualità delle decisioni**: la decisione di Shadow Mode (sempre
  `NO_TRADE`, sempre con motivazione esplicita e tracciabile) è
  *internamente* coerente e mai arbitraria — ma la domanda "la decisione è
  quella giusta nel merito?" non è risolvibile qui, perché la premessa
  (regola sintetica, non autorizzata) è stata scelta apposta per non avere
  merito operativo. Il risultato onesto è: **il motore applica
  correttamente una regola di governance (autorizzazione) che qui esclude
  il 100% delle proposte** — una proprietà del *gate*, non della
  *strategia*.
- **Vantaggio statistico reale**: **nessuno misurato, nessuno rivendicato.**
  1036/1036 segnali con direzione sono "decisioni prive di evidenza
  statistica" nel senso che conta: nessun backtest, nessuna significatività,
  nessuna attribuzione di costo/esito è stata calcolata per questa regola.

## 9. Rischi di overfitting

- **Overfitting di regola**: nullo per costruzione — N=20 è un parametro
  riusato (non scelto guardando i 1036 risultati), e la regola non è mai
  stata modificata dopo aver visto l'esito (il tentativo scartato in §4 è
  stato abbandonato per un motivo strutturale misurato *prima* di guardare
  qualunque distribuzione di segnali, non per migliorare un risultato).
- **Overfitting di selezione del dataset**: il dataset non è stato scelto
  tra più alternative per ottenere un risultato gradito — è l'unico
  dataset storico locale con provenienza già completamente documentata e
  hash-verificata trovato in questo worktree.
- **Rischio residuo esplicito**: la scelta di escludere l'ultima barra di
  confine (§2) e la scelta delle due colonne di contesto (`close`, `atr`,
  `session`) per il `market_state` sono decisioni di progettazione, non
  derivate dai dati — documentate qui proprio per renderle ispezionabili e
  contestabili.

## 10. Funzionalità mancanti

- Nessun log storico reale di decisioni per-strategia allineato a questo
  periodo (§4) — limite dei dati disponibili in questo ambiente, non del
  motore.
- Nessun modello di prezzo eseguibile/costo/slippage collegato: **nessuna
  metrica economica calcolata** (EV, profit factor, expectancy). La
  missione vieta esplicitamente di inventarne una in assenza di prezzi
  eseguibili reali — rispettato.
- Il disegno attuale (strategia orfana per costruzione) non esercita mai i
  percorsi BUY/SELL/WAIT/conflitto *autorizzati* del motore su dati reali
  su scala — quei percorsi restano validati solo dalle fixture a mano
  della Fase 5D (17/17 PASS) e da test mirati di questa fase
  (`test_b7b_*`). Una fase futura con un vero `strategy_id` registrato e
  dati storici allineati colmerebbe questo gap.
- Nessuna interfaccia di query (CLI/API); il replay è pensato per essere
  eseguito da test o da un notebook di ricerca offline.
- Performance non ottimizzate (~5–6s per 4808 eventi, dominato dal
  ricalcolo dell'hash del generatore ad ogni evento) — non un problema di
  correttezza, solo non ottimizzato per questa fase.

## Raccomandazione GO / INVESTIGATE / BLOCKED

### **GO** — per la sola prosecuzione dello sviluppo offline.

Motivazione: il motore Fase 5D, messo alla prova su 4808 eventi causali
reali (non solo 7 fixture a mano), si comporta in modo deterministico,
causale, e rifiuta correttamente input duplicati/fuori-ordine/incompleti
senza eccezioni nascoste. Il gate di autorizzazione regge su scala. Il log
hash-concatenato (4808 record, 7.193.755 byte,
sha256 `9868e5e8a4fc2882a08bbe36c12e807bd1956f01d7720b017c0274f0f41427d9`)
rileva manomissioni anche a questa scala.

**Questo GO copre esclusivamente l'idoneità tecnica a continuare lo
sviluppo offline del motore.** Non è:
- un'autorizzazione a eseguire trade, reali o demo;
- una dimostrazione di vantaggio statistico per qualunque regola o
  strategia;
- un'autorizzazione a collegare questo motore a Jarvis o alla coda
  comandi;
- un'autorizzazione ad abilitare nuovi filtri o a promuovere strategie.

Condizione per una futura integrazione (prerequisiti, non promesse):
1. Un log storico reale di decisioni di una strategia registrata, allineato
   temporalmente a un dataset altrettanto ben documentato di questo.
2. Un modello di prezzo/costo/esito eseguibile, prima di qualunque metrica
   economica.
3. Revisione indipendente (Codex/Scalper) di `baseline_signal.py` e
   `replay.py` prima di qualunque uso oltre l'osservazione.
4. Autorizzazione esplicita dell'utente per ciascun nuovo collegamento.

---

## 11. Addendum (2026-10-20) — linguaggio resistenza/liquidità e riuso di Research Intelligence

Estensione richiesta dall'utente sullo stesso lavoro (non una nuova fase):
riformulazione delle domande SE/ALLORA nel linguaggio di resistenza/supporto/
liquidità usato operativamente su XAUUSD, e riuso esplicito di
`research_intelligence_v1`. **Nessuna modifica alla logica causale, al
dataset, ai parametri (N=20) o alle decisioni**: solo rietichettatura
testuale descrittiva, verificata non alterare la matrice delle decisioni
(`test_c2_relabelling_does_not_change_the_real_dataset_decision_matrix`).

### 11.1 Preflight ripetuto

HEAD worktree confermato invariato (`a650ee6a...`), branch Cursor verificato
di nuovo read-only (`bdab7e47...`, stesso SHA di Fase 5D/5E), nessun file
toccato dalla revisione Windows Orchestration (svolta in una cartella
completamente separata, `C:\Users\User\ClaudeWork\MISSION-ORCH-WINDOWS-INTEGRATION-V1\`,
fuori da questo worktree).

### 11.2 Rietichettatura resistenza/supporto/liquidità

In `replay.py::_scenarios_for()`:

| Prima (Fase 5E originale) | Ora | Logica numerica |
|---|---|---|
| `close_above_rolling20_high_atr` | `price_closes_above_the_prior_20_bar_resistance_range_high` | **invariata**: `close > max(close[i-20..i-1])` |
| `close_below_rolling20_low_atr` | `price_closes_below_the_prior_20_bar_support_range_low` | **invariata**: `close < min(close[i-20..i-1])` |
| `breakout_confirmed_continuation` | `resistance_break_confirmed_continuation` | solo testo descrittivo |
| `contrary_sell_signal_appears_later` | `contrary_sell_side_liquidity_appears_in_a_later_bar` | solo testo descrittivo, mai usato per rivedere la decisione |

`event_id` è derivato da hash generatore + timestamp causale + simbolo/
timeframe + azioni candidate + qualità dati — **non** da questi campi
testuali: la rietichettatura non altera l'identità di nessun evento
(confermato da `test_c1`/`test_c2`). Il log shadow è stato rigenerato:
4808 record, catena verificata intatta, nuovo hash
`54c6b6e5ef2832b20159fe743f37f7f797db248ef9de4e42a255d17a80557e31`
(7.497.175 byte — la crescita rispetto al log precedente è dovuta solo alla
maggiore lunghezza delle stringhe descrittive).

### 11.3 Riuso di Research Intelligence — risultato reale, non forzato

`research_intelligence_check.py` (nuovo, minimo) richiama **senza
modificarlo** `research_intelligence_v1.authorization.classify()` — lo
stesso classificatore fail-closed già usato dal ciclo di ricerca autonomo —
per classificare l'azione "replay Fase 5E" stessa.

Risultato effettivo (non scelto a posteriori): **`APPROVAL_REQUIRED` per
ogni kind provato** (`SYNTHETIC_DRY_RUN`, `REVIEW_EXPERIMENT`,
`INTEGRITY_CHECK`, `RUN_EXPERIMENT_REAL_DATA`), perché la regola
"stricter-only" del classificatore eleva qualunque kind non appena
`real_data=True` — ed è vero: il replay legge barre H4 reali. Un kind non
catalogato risulta `PROHIBITED` (fail-closed, `test_c4`).

**Lettura onesta di questo risultato**: se questo replay fosse stato
proposto come azione autonoma del ciclo di ricerca, lo stesso catalogo lo
avrebbe bloccato in attesa di approvazione umana — esattamente coerente con
il fatto che questa fase non è mai stata eseguita come azione autonoma, ma
sempre su mandato esplicito dell'utente in chat (un canale di autorizzazione
più forte, non uno scorciatoia rispetto al catalogo). Il riuso qui non serve
a "sbloccare" nulla: serve a dimostrare che il canale di autorizzazione
usato è già più conservativo di quello che il ciclo autonomo richiederebbe
da solo.

### 11.4 Mappatura diretta delle domande SE/ALLORA (XAUUSD)

| Domanda | Risposta dal replay reale (4808 barre) | Meccanismo |
|---|---|---|
| SE XAUUSD rompe una resistenza, quali scenari sono possibili? | Registrati 3 scenari alternativi per ciascuno dei 620 eventi BUY reali: continuazione confermata, fallimento con rientro nel range, comparsa di liquidità contraria successiva | `alternative_scenarios` per evento, mai una probabilità |
| SE la rottura fallisce, cosa cambia? | Nulla nella decisione già registrata (mai rivista con dati futuri); il campo `invalidations` descrive la condizione **senza** alterare il record — verificato da `test_3c`/`test_b2` (invarianza a campi futuri) | append-only, no revisione retroattiva |
| SE compare liquidità contraria, cosa dobbiamo osservare? | `contrary_sell_side_liquidity_appears_in_a_later_bar` / `contrary_buy_side_liquidity_appears_in_a_later_bar` — testo osservativo, non un trigger: nessun codice usa questo campo per agire | puramente descrittivo |
| SE BUY e SELL sono in conflitto, cosa conviene fare? | Nei dati reali: **mai osservato** (`BOTH`=0/4808, §7 matrice). Il meccanismo `BUY_SELL_CONFLICT`→WAIT esiste e passa nelle fixture sintetiche di Fase 5D, ma non è stato esercitato su dati reali in questa fase | `arbiter.py::REASON_BUY_SELL_CONFLICT`, non raggiunto qui |
| SE mancano conferme, cosa serve per prendere una decisione? | Le 20 barre di warmup sono dichiarate `INVALID_DATA`, mai trattate come evento valido; nelle fixture Fase 5D una strategia realmente autorizzata con evidenza vuota produce `WAIT`/`INSUFFICIENT_EVIDENCE` | `arbiter.py::REASON_INSUFFICIENT_EVIDENCE` |
| SE aspettiamo, otteniamo un vantaggio reale o overfitting? | **NEXUS non sa rispondere con questo disegno** (vedi §11.5) | — |

### 11.5 Caso esplicito in cui NEXUS non sa rispondere

La domanda sul vantaggio di un WAIT reale non è dimostrabile da questo
replay: la strategia sintetica usata è deliberatamente non registrata, per
cui Shadow Mode qui produce **sempre** `NO_TRADE`, mai `WAIT` — il percorso
WAIT/evidenza-insufficiente esiste ed è testato solo su 1 fixture sintetica
di Fase 5D, non su scala reale. Per rispondere davvero servirebbe: (a) una
strategia realmente `ACTIVE` nel registro, (b) un log storico reale delle
sue decisioni originali sullo stesso periodo, (c) un modello di costo/esito
eseguibile — nessuno dei tre è disponibile in questo ambiente offline.
Dichiarato qui esplicitamente invece di essere eluso o stimato a mano.

### 11.6 Test aggiornati

`server/tests/test_phase5d_shadow_engine_v1.py` (17) +
`server/tests/test_phase5e_causal_shadow_replay_v1.py` (26, di cui 4 nuovi
per questo addendum: `test_c1`…`test_c4`) = **43/43 PASS**.

---

**Stop obbligatorio rispettato**: nessuna integrazione nell'EA, nessun
collegamento a Jarvis, nessun nuovo filtro abilitato, nessuna promozione
automatica di strategie, Fase 5F non avviata automaticamente. La missione
Windows Orchestration resta separata e non è stata toccata in questa
sessione.
