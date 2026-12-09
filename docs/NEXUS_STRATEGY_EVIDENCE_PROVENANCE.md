# NEXUS — PROVENIENZA DEI RISULTATI STORICI PER STRATEGIA

> Fase A, punto 7. **Documento generato** da `contracts/gen_strategy_docs.py`.
> Non contiene giudizi: solo da dove viene ogni numero.

| | |
|---|---|
| Round corrente | `sweep37-baseline-e6ce816` |
| Strategie live | 56 |
| Misurate sul round corrente | **8** |
| Con dato surrogato (altro round) | **3** |
| Mai misurate | **45** |

## I tre stati

| Stato | Significa | Si puo' usare per… |
|---|---|---|
| `MEASURED` | passata isolata completata sul round corrente, con `run_id` | confrontare il comportamento del trigger dentro la stessa campagna |
| `SURROGATE` | esistono numeri, ma di un altro round | **niente che riguardi il codice attuale** |
| `UNKNOWN` | nessuna passata isolata | niente: assenza di misura, non misura di assenza |

Avvertenza che accompagna **tutti** i numeri, presa dal knowledge base e non
riscritta:

> PF/WR/expectancy del round corrente: strategia ISOLATA, lotto fisso 0.01, DataCollectionMode - misurano il comportamento del trigger, non il P&L di portafoglio

Misurano il **comportamento del trigger** isolato a lotto fisso. Non sono un
edge, e non sono il P&L di portafoglio.

---

## Round corrente — 8 strategie

| Strategia | Trade | WR % | PF | Exp. R | run_id |
|---|---|---|---|---|---|
| `MACD` | 1244 | 55.95 | 0.79 | -0.038 | `sweep37-baseline-e6ce816__S03__MACD__20260718_205653` |
| `ADX_RSI` | 915 | 48.55 | 0.82 | -0.028 | `sweep37-baseline-e6ce816__S01__ADX_RSI__20260718_161350` |
| `TSI` | 839 | 54.86 | 0.76 | -0.028 | `sweep37-baseline-e6ce816__S05__TSI__20260719_022556` |
| `BJORGUM` | 397 | 49.02 | 0.68 | -0.071 | `sweep37-baseline-e6ce816__S06__BJORGUM__20260719_052449` |
| `LIQ_SWEEP` | 292 | 50.0 | 1.04 | 0.004 | `sweep37-baseline-e6ce816__S07__LIQ_SWEEP__20260719_080122` |
| `FVG_CONT` | 251 | 45.85 | 0.96 | -0.013 | `sweep37-baseline-e6ce816__S08__FVG_CONT__20260719_193743` |
| `BREAKOUT_ACC` | 216 | 47.59 | 0.85 | -0.024 | `sweep37-baseline-e6ce816__S09__BREAKOUT_ACC__20260720_184509` |
| `BOLLINGER` | 144 | 55.14 | 0.79 | -0.033 | `sweep37-baseline-e6ce816__S02__BOLLINGER__20260718_190107` |

---

## Dato surrogato — 3 strategia

```text
strategy:             SAR
historical_status:    SURROGATE
source_round:         round precedente (file 20260717)
current_isolated_run: MISSING
run_id:               assente
trades:               261   PF 0.6   exp -0.09R
```

Nota registrata nel knowledge base:

> ATTENZIONE: file piu' recente disponibile per S04 datato 17/07 (round precedente): la passata S04 del round corrente non risulta nei report

`SAR` va **programmata per una nuova passata isolata**. I numeri
restano leggibili ma non descrivono il codice della baseline corrente, e non
vanno usati per giudicarla.
```text
strategy:             WICK_SWEEP_RECLAIM
historical_status:    SURROGATE
source_round:         data storica non strutturata (2026-09-12), senza run_id/round
current_isolated_run: MISSING
run_id:               assente
trades:               112   PF 0.8   exp NoneR
```

Nota registrata nel knowledge base:

> Primo Fast Smoke reale (2026.06.01-08.26, selector 55 isolato) completato: 112 trade, WR 48.21%, PF 0.80 (report MT5) / 0.78 (pnl reale ricalcolato). Coorte sweep e disponibilita' reclaim IDENTICHE allo shadow (181=181, 122~123) - parita' causale raggiunta. L'edge economico (shadow: WR 59.2%/PF 5.80) NON sopravvive all'esecuzione reale: causa quantificata in slippage fill-vs-trigger_price (mediana +42.6 pip, dovuto al campionamento M15 della detection) che distorce il rischio/rendimento nominale 25/100 fisso. Vedi vault WICK_SWEEP Entry Timing Study sezione 9.

`WICK_SWEEP_RECLAIM` va **programmata per una nuova passata isolata**. I numeri
restano leggibili ma non descrivono il codice della baseline corrente, e non
vanno usati per giudicarla.
```text
strategy:             Z_SCORE_BREAKOUT
historical_status:    SURROGATE
source_round:         non registrato
current_isolated_run: MISSING
run_id:               assente
trades:               557   PF 1.29   exp NoneR
```

Nota registrata nel knowledge base:

> None

`Z_SCORE_BREAKOUT` va **programmata per una nuova passata isolata**. I numeri
restano leggibili ma non descrivono il codice della baseline corrente, e non
vanno usati per giudicarla.

---

## Mai misurate — 45 strategie

Tutte girano. Nessuna ha una passata isolata.

| Strategia | Sel | TF | Funzione research | Collisione | Bug storici | Fix registrati |
|---|---|---|---|---|---|---|
| `3COMMAS_BOT` | 48 | H1 | `—` | — | 0 | 0 |
| `AMD_CONT` | 28 | M30 | `sig_amd_cont` | — | 1 | 3 |
| `AMD_REVERSAL` | 24 | M15 | `sig_amd_reversal` | — | 1 | 0 |
| `BAR_UPDN` | 43 | M15 | `—` | — | 0 | 0 |
| `BB_SQUEEZE` | 12 | D1 | `sig_bb_squeeze` | — | 1 | 2 |
| `CRT` | 38 | M30 | `sig_crt` | — | 0 | 0 |
| `DISP_REBAL` | 35 | H4 | `sig_disp_rebal` | — | 1 | 2 |
| `ELLIOTT` | 36 | H4 | `—` | — | 1 | 0 |
| `EMA_PULLBACK` | 11 | H4 | `sig_ema_pullback` | — | 1 | 2 |
| `FVG_MIT` | 19 | H4 | `sig_fvg_mit` | — | 1 | 3 |
| `FVG_MIT_WINDOW` | 39 | H4 | `sig_fvg_mit_window` | — | 0 | 0 |
| `ICHIMOKU` | 13 | H4 | `sig_ichimoku` | — | 1 | 2 |
| `ICHIMOKU_HULL_MACD` | 47 | H4 | `—` | — | 0 | 0 |
| `IFVG` | 18 | H4 | `sig_ifvg` | — | 2 | 3 |
| `JUDAS_SWING` | 29 | — | `sig_judas_swing` | — | 1 | 0 |
| `LDN_REVERSAL` | 30 | M15 | `sig_ldn_reversal` | — | 1 | 2 |
| `LEVEL_CONFLUENCE` | 50 | M15 | `—` | — | 0 | 0 |
| `LEVEL_CONFLUENCE_M5` | 51 | M5 | `—` | — | 0 | 0 |
| `LEVEL_REACTION` | 52 | M15 | `—` | — | 0 | 0 |
| `LEVEL_REACTION_M5` | 53 | M5 | `—` | — | 0 | 0 |
| `LIQ_VOID` | 34 | H4 | `sig_fvg_cont_ext` | FVG_CONT | 1 | 3 |
| `LONDON_BO` | 10 | H4 | `sig_london_bo` | — | 1 | 2 |
| `MACD_SMA200` | 45 | H4 | `—` | — | 0 | 0 |
| `MALAYSIAN_SNR` | 26 | M30 | `sig_malaysian_snr` | — | 3 | 2 |
| `NY_REVERSAL` | 31 | — | `sig_ny_reversal` | — | 1 | 2 |
| `OB_MIT` | 20 | D1 | `sig_ob_mit_ext` | — | 2 | 3 |
| `ORDER_BLOCK` | 15 | D1 | `sig_order_block_ext` | — | 1 | 2 |
| `OTE_CONT` | 25 | D1 | `sig_ote_cont` | — | 2 | 2 |
| `PIVOT_WICK` | 49 | M15 | `—` | — | 1 | 0 |
| `PMAX` | 44 | H1 | `—` | — | 0 | 0 |
| `PO3` | 33 | — | `sig_po3` | — | 1 | 0 |
| `RANGE_FADE` | 37 | D1 | `sig_bollinger` | BOLLINGER | 3 | 3 |
| `RSI_DIV` | 14 | H1 | `sig_rsi_div` | — | 1 | 0 |
| `RSI_DIV_PINE` | 46 | H1 | `—` | — | 0 | 0 |
| `SH_BMS_RTO` | 21 | D1 | `sig_sh_bms_rto` | — | 1 | 2 |
| `SH_BMS_RTO_V2` | 40 | H1 | `sig_sh_bms_rto_v2` | — | 0 | 0 |
| `SILVER_BULLET` | 23 | M15 | `sig_silver_bullet` | — | 1 | 2 |
| `SMS_BMS_RTO` | 22 | D1 | `sig_sms_bms_rto` | — | 1 | 0 |
| `STRUCT_REACT` | 16 | H4 | `sig_struct_react` | — | 1 | 0 |
| `SWING_FALSEBREAK` | 41 | H1 | `—` | — | 0 | 0 |
| `THREE_BAR_DELIVERY_BREAK` | 27 | H4 | `sig_cisd` | — | 1 | 3 |
| `TURTLE_SOUP` | 17 | H1 | `sig_turtle_soup` | — | 0 | 1 |
| `VOLATILITY_BREAKOUT_CONFIRMED` | 56 | H4 | `sig_volatility_breakout_confirmed` | — | 0 | 2 |
| `WEEKLY_EXP` | 32 | D1 | `sig_weekly_exp` | — | 1 | 2 |
| `WICK_SWEEP_REV` | 54 | H4 | `—` | — | 1 | 0 |

---

## Cosa serve per chiudere questa pagina

48 passate isolate: le 45 mai eseguite piu' quella
surrogata, sulla baseline corrente. Finche' mancano, ogni affermazione sul
portafoglio riguarda 8 strategie su 56 ed e' estesa alle altre
per analogia — che non e' evidenza.

## Collegamenti

`docs/NEXUS_STRATEGY_INVENTORY.md` · `docs/NEXUS_STRATEGY_MISMATCH_REPORT.md` ·
`docs/NEXUS_STRATEGY_PRIORITY_MATRIX.md`
