# NEXUS — riferimento esecuzione delle 37 strategie (04/08)

Preparato su richiesta esplicita ("ho bisogno della lista di tutte le
strategie... dimmi come avviene la loro esecuzione 1 per 1"). Copre le
37 strategie "live" del roster NEXUS (più ELLIOTT, che non ha una
versione Python — solo Pine — quindi non è testabile qui). Per ognuna:
famiglia, come genera il segnale, come calcola SL/TP, se la fedeltà
verso il vero MQL5 è stata verificata in questa sessione, e lo stato
attuale.

## Come funziona l'esecuzione in generale (tutte le strategie)

Il motore Python (`server/backtest.py`) valuta **una barra chiusa alla
volta**, mai in tempo reale/tick. Per ogni strategia esiste una funzione
`sig_X(candele, indicatori, i)` che guarda solo dati fino alla barra `i`
(mai barre future — nessun lookahead) e ritorna `1` (compra), `-1`
(vendi) o `0` (niente). Regole comuni a tutte:

1. **Ingresso storico = chiusura della barra** (non un ordine pendente al
   massimo/minimo). Dal 06/08 il motore espone anche l'opzione esplicita
   `entry_mode="next_open"`: il segnale usa la barra chiusa, ma il fill e il
   filtro trend usano l'open successivo e la posizione viene gestita gia'
   sull'intera barra d'ingresso. Gli audit D1 nuovi devono preferire questa
   modalita'; `same_close` resta il default soltanto per compatibilita' con i
   risultati storici.
2. **SL/TP**: o generico (multiplo di ATR, configurabile), o **strutturale
   e fisso** se la strategia è nel dict `STRATEGY_SLTP_ALWAYS` (il vero
   MQL5 usa un livello di prezzo — sweep, range asiatico — non un
   multiplo ATR libero; per queste strategie i parametri di stop/target
   generici NON hanno effetto, lezione #17).
3. **Una sola posizione alla volta** (per l'intero motore, non solo per
   strategia) — un nuovo segnale mentre sei già dentro un trade viene
   ignorato. Questo è il limite architetturale di cui abbiamo appena
   parlato (da affrontare).
4. **Filtri opzionali applicabili a QUALUNQUE strategia** dal chiamante
   (non fanno parte della logica della strategia stessa): `htf_filter`
   (trend su media mobile), `confirm_bars` (il segnale deve reggere N
   barre), `breakeven_r`/`trailing_atr` (gestione dopo l'apertura),
   `cooldown_bars`, `session_filter`, e ora `pyramid_max_legs` (vedi
   sessione precedente).

## Legenda colonne

- **Fedeltà**: `✅ verificata` = confrontata riga-per-riga col vero MQL5
  in questa sessione (04/08), corretta se serviva. `⚠️ non verificata` =
  mai confrontata con questo rigore, il codice Python è un'approssimazione
  non controllata. `🔶 nota divergenza` = un problema reale è stato
  trovato ma NON corretto (bassa priorità dichiarata, quasi sempre
  perché la strategia è già disattivata nell'EA reale).
- **SL/TP**: `strutturale` = formula propria fedele (STRATEGY_SLTP_ALWAYS
  o STRATEGY_TARGETS_ALWAYS), `generico` = multiplo ATR configurabile.

---

## Famiglia AMD (Accumulation-Manipulation-Distribution, a sessione)

| Strategia | Selector | Esecuzione | SL/TP | Fedeltà |
|---|---|---|---|---|
| **AMD_CONT** | 28 | Continuazione dopo la fase di manipolazione: rottura del range asiatico + ritorno (retest) sul lato giusto, filtro sessione LONDON/NY | strutturale (livello range asiatico ± buffer ATR) | ✅ verificata (deep-dive completo, 04/08) |
| **AMD_REVERSAL** | 24 | Sweep del range asiatico + CHoCH strutturale (frattale) nella direzione opposta | strutturale (livello di sweep ± buffer ATR) | ✅ verificata (04/08, CHoCH corretto da proxy vecchio) |
| **PO3** | 33 | Ciclo Accumulation→Manipulation→Distribution, entry su CHoCH strutturale | TP strutturale, **SL generico** (formula SL reale non trovata/confermata) | ✅ CHoCH verificato, ⚠️ SL non confermato |

## Famiglia LIQUIDITY (sweep di liquidità)

| Strategia | Selector | Esecuzione | SL/TP | Fedeltà |
|---|---|---|---|---|
| **TURTLE_SOUP** | 17 | Sweep PDH/PDL (o Asia) + candela di rigetto (corpo≥0.4×ATR) che richiude oltre il livello | strutturale (livello di sweep ± 0.5×ATR, TP a 2.0×R) | ✅ verificata, **deep-dive completo (67/100)** |
| **SH_BMS_RTO** | 21 | State machine 3 stadi: sweep → (entro 20 barre) rottura struttura con corpo≥0.8×ATR → attesa ritorno (entro 15 barre) nella zona d'origine | strutturale (min/max sweep+origine ± 0.5×ATR, TP fisso 2.6×ATR) | ✅ verificata (appena riscritta, questa sessione) |
| **SMS_BMS_RTO** | 22 | Controllo composito STESSA barra: failure swing (10 vs 20 barre) + CHoCH opposto + candela di rigetto + prezzo in metà range giusta | strutturale (estremo 10 barre ± 0.5×ATR, TP fisso 2.6×ATR) | ✅ verificata (appena riscritta) |
| **BJORGUM** | 6 | Bounce vicino all'estremo delle 30 barre precedenti | generico | ✅ MQL/Python verificata e ritardo Pine corretto; **disattivata** perché il bounce live fallisce TRAIN |
| **LIQ_SWEEP** | 7 | D1: sweep a cascata Asia/Daily/Weekly/Monthly, EQ fallback + colore e corpo >=0,7 ATR | ATR 1,5/3, EMA200, overlay trail 2,5 dopo +1 ATR | causalita D1/Pine corretta; fallisce TEST 21/PF0,44, stress0,41; long-only post-hoc non validato — **disattivata** |
| **MALAYSIAN_SNR** | 26 | Legacy: estremi di 12 chiusure H4 + rigetto D1; non e' la close->open impulse line dei manuali | geometria legacy + EMA200/score esterni | **disattivata 13/08**: le varianti fonte H4 falliscono TRAIN; contratto esatto Daily/H4 -> H1/M15 richiede storico M15 lungo |
| **STRUCT_REACT** | 16 | Motore "reazione" strutturale dedicato (score composito) | generico | 🔶 divergenza nota, non corretta — **disattivata nell'EA reale** (perde soldi su dati veri) |
| **THREE_BAR_DELIVERY_BREAK** (alias CISD) | 27 | 3 candele consecutive nella stessa direzione poi rottura | generico | ⚠️ non riverificata in questo giro 04/08 |

## Famiglia MOMENTUM

| Strategia | Selector | Esecuzione | SL/TP | Fedeltà |
|---|---|---|---|---|
| **ADX_RSI** | 1 | ADX + RSI incrocio soglie | generico | ✅ verificata, già fedele (nessuna correzione) |
| **MACD** | 3 | Incrocio linea MACD/signal | generico | ✅ verificata, già fedele |
| **RSI_DIV** | 14 | Divergenza prezzo/RSI | generico | ✅ verificata, già fedele |
| **SAR** | 4 | **Condizione di stato** (non flip): SAR vs prezzo + EMA9>EMA21 | generico | ✅ semantica verificata; buffer iSAR non confrontato barra-per-barra; **disattivata** dopo TRAIN negativo della forma live |
| **TSI** | 5 | Vero TSI a doppio smoothing (Blau) + cross linea segnale | generico (testata con successo anche piramidazione) | ✅ verificata (riscritta, prima era una semplificazione mai realmente TSI) |

## Famiglia PATTERN

| Strategia | Selector | Esecuzione | Fedeltà |
|---|---|---|---|
| **ELLIOTT** | 36 | Onde di Elliott | **nessuna versione Python** — solo portata su Pine, non testabile in questo motore |

## Famiglia SESSION (gate orario ICT)

| Strategia | Selector | Esecuzione | SL/TP | Fedeltà |
|---|---|---|---|---|
| **SILVER_BULLET** | 23 | State machine 3 stadi in killzone (Londra/AM/PM, ora US EDT/EST): sweep → displacement+BOS → FVG → ritorno (entro 15 barre) | strutturale (sweep level ± 0.6×ATR, TP fisso 2.8×ATR) | ✅ verificata (riscrittura completa, prima sparava al solo sweep) |
| **JUDAS_SWING** | 29 | Sweep sessione + CHoCH strutturale | strutturale | ✅ verificata (CHoCH corretto) |
| **LDN_REVERSAL** | 30 | Sweep Londra + CHoCH strutturale | strutturale | ✅ verificata (CHoCH corretto) |
| **NY_REVERSAL** | 31 | Sweep NY + CHoCH strutturale | strutturale | ✅ CHoCH corretto, ⚠️ **limite dichiarato**: il vero MQL5 aggrega tick M5 con conversione BST/UTC per l'hi/lo di Londra — non replicabile in questo motore a singolo TF, resta un'approssimazione a finestra di barre H4 |
| **WEEKLY_EXP** | 32 | Sconto/premio settimanale + displacement H4 + BOS/CHoCH + Fibonacci | strutturale (livelli settimanali, TP anche da estensione Fibonacci) | ✅ verificata (prima condivideva un proxy generico con LONDON_BO — corretto) |

## Famiglia SMC (Smart Money Concepts)

| Strategia | Selector | Esecuzione | SL/TP | Fedeltà |
|---|---|---|---|---|
| **ORDER_BLOCK** | 15 | State machine: impulso (corpo≥1.2×ATR) che rompe uno swing a 15 barre (BOS) → zona d'origine opposta obbligatoria → attesa ritorno (20 barre) con rigetto chiuso + touch live + trend H1 | generico (NXS_DefaultSLTP) | core causale corretto e testato; gate H1 fisso/reazione globale non riproducibili su 10 anni — **disattivata** dopo TRAIN PF 0,33 |
| **OB_MIT** | 20 | NXR OFF: core ORDER_BLOCK con attribuzione e profilo propri; NXR ON: zone M15/H1 + trigger di reazione M15 | base: ATR 1,5/4 + trailing 2,5 dopo 0,5 ATR; NXR: strutturale | riparati hook muto/selector/profilo; base **disattivata** dopo TRAIN PF 0,31; NXR non validata per mancanza storico M15 |
| **IFVG** | 18 | Base NXR-off: FVG H4 a età fissa invalidato + reazione + CHoCH sulla stessa barra; NXR-on: lifecycle M15/H1 + reaction M5 | base: bordo gap ±0,5 ATR, TP 2,4 ATR; NXR: strutturale | timing Pine corretto; il CHoCH blocca 15/16 invalidazioni e lascia 1 trade base; challenger stateful numerose ≤PF1 sul TRAIN; NXR non validato — **disattivata** |
| **FVG_MIT** | 19 | Base NXR-off: rigetto D1 chiuso, poi BID nella zona a eta fissa durante la D1 seguente; NXR-on: lifecycle M15/H1 + reaction M15 | base: bordo zona +/-0,4 ATR, TP 2,5 ATR; NXR: strutturale | timing Python/Pine corretto; base open-only TRAIN 18/PF0,82; challenger stateful CE fallisce VALIDATION 12/PF0,75; NXR non validato — **disattivata** |
| **FVG_CONT** | 8 | Gap H4 a 3 candele + struttura H1 fissa (lower-TF) + reazione direzionale + veto reazione globale | ATR 1/4,5; EMA200 H4; trailing 2,5 dopo +1 ATR | falso H1 sintetico e timing Pine corretti; challenger D1 fallisce TEST PF 0,67; H1 production ha solo 22 trade recenti — **disattivata** |
| **LIQ_VOID** | 34 | **Proxy dichiarato di FVG_CONT**, ma usa la versione con filtro EMA50 locale e non il contratto H1/reaction | generico | ⚠️ non verificata indipendentemente — proxy esplicitamente diverso dal bersaglio |
| **OTE_CONT** | 25 | Fibonacci H1 cross-TF + gate BOS | generico | 🔶 divergenza nota, non corretta — **disattivata nell'EA reale** |
| **DISP_REBAL** | 35 | Displacement + ribilanciamento | generico | 🔶 divergenza nota, non corretta — **disattivata nell'EA reale** |

## Famiglia TREND

| Strategia | Selector | Esecuzione | SL/TP | Fedeltà |
|---|---|---|---|---|
| **BREAKOUT_ACC** | 9 | Accettazione sopra/sotto un range a 20 barre (2 chiusure consecutive) | generico | ✅ verificata, già fedele |
| **EMA_PULLBACK** | 11 | Trend persistente (5 barre) + impulso precedente + pullback con rigetto + filtro EMA50 | generico | ✅ verificata (riscrittura completa, prima solo un cross istantaneo) |
| **LONDON_BO** | 10 | Rottura H1 del range asiatico `[00,07)` in sessione Londra, corpo/buffer/CLV | generico | verificata e corretta D1->H1 + limite Asia esclusivo; **disattivata** dopo fallimento TRAIN H1 |
| **ICHIMOKU** | 13 | Nuvola Ichimoku con shift 26 barre in avanti | generico | ✅ verificata (shift Kumo corretto) — ma **disattivata nell'EA reale** |

## Famiglia VOLATILITY

| Strategia | Selector | Esecuzione | SL/TP | Fedeltà |
|---|---|---|---|---|
| **BOLLINGER** | 2 | Chiusura fuori banda + rientro | generico | ✅ verificata (corretto bug di mixing-shift) |
| **RANGE_FADE** | 37 | State machine: range 40 barre con persistenza ADX, stabilita', tocchi, occupazione midpoint e rigetto del bordo | strutturale (bordo ±0,4 ATR; target min tra midpoint e 2R) | verificata e riscritta dal vero MQL; **disattivata** dopo fallimento TRAIN |
| **BB_SQUEEZE** | 12 | Compressione bande (percentile) + espansione | generico | ✅ verificata (proxy 40-bar sostituito con macchina a stati 150/p20/min5/one-shot) — **disattivata nell'EA reale** |

---

## Le 15 strategie disattivate nell'EA reale

`NXS_Profile_Enabled()` nel vero MQL5 disabilita di default: **BB_SQUEEZE,
STRUCT_REACT, DISP_REBAL, OTE_CONT, ICHIMOKU, LONDON_BO, RANGE_FADE, SAR,
BJORGUM, ORDER_BLOCK, OB_MIT, FVG_CONT, FVG_MIT, IFVG e LIQ_SWEEP**.
LIQ_SWEEP e' stata aggiunta il 12/08 dopo il fallimento del TEST sigillato;
le strategie FVG e le altre correzioni staged sono documentate nelle sezioni
dedicate. LONDON_BO, RANGE_FADE, SAR, BJORGUM, ORDER_BLOCK e OB_MIT sono state aggiunte il 06/08
dopo gli audit staged:
le prime due falliscono il TRAIN; la forma live SAR fallisce il TRAIN mentre il
challenger si ferma per validation insufficiente; il bounce live BJORGUM
fallisce il TRAIN mentre il breakout challenger resta research-only in attesa
di dati piu' lunghi e specifica broker. ORDER_BLOCK apre tutti i segnali del
core ma fallisce gia' il TRAIN, quindi non e' un problema di blocchi del
simulatore. Il percorso base OB_MIT e' stato sbloccato ma fallisce allo stesso
modo; il percorso NXR e' un contratto M15/H1 distinto ancora senza dati lunghi.
Per 3 su 15 (`STRUCT_REACT`, `OTE_CONT`,
`DISP_REBAL`) le divergenze di fedeltà trovate NON sono state corrette:
priorità bassa deliberata, dato che sono già fuori uso nel prodotto reale.

## Condivisioni di funzione ancora dichiarate

- **ORDER_BLOCK / OB_MIT**: condividono il core solo con `InpNXR_Enable=false`;
  attribuzione e profilo sono separati. Con NXR acceso OB_MIT e' un'altra
  macchina multi-timeframe e non va piu' descritta come alias.
- (La collisione SH_BMS_RTO/SMS_BMS_RTO è stata risolta questa sessione
  — ora hanno logica propria, vedi sopra.)

## Cosa NON è ancora verificato con lo stesso rigore delle altre

`LIQ_VOID`, `LIQ_SWEEP`, `MALAYSIAN_SNR`, `THREE_BAR_DELIVERY_BREAK`, e
le 3 strategie disattivate (`STRUCT_REACT`, `OTE_CONT`, `DISP_REBAL`) — i
loro numeri nei test vanno presi con la stessa cautela
riservata a qualunque risultato non ancora controllato riga-per-riga.
