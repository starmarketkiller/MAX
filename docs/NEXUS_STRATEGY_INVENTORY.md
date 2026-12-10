# NEXUS — INVENTARIO CANONICO DELLE STRATEGIE

> Consegna 1 del `NEXUS_CLOUD_STRATEGY_WORK_PACKAGE_v1` (§27.1, §27.2, §27.6),
> aggiornato dalla Fase A.
> **Documento generato** da `contracts/gen_strategy_docs.py` a partire da
> `contracts/strategy-registry.json`. Non modificarlo a mano: rigeneralo.

| | |
|---|---|
| Strategie nel registro | 83 (56 live, 27 research-only) |
| Round di sweep corrente | `sweep37-baseline-e6ce816` |
| Misurate sul round corrente | 8 |
| Con dato surrogato | 3 |
| Mai misurate | 45 |
| Collisioni di implementazione | 0 |
| Conflitti fra stato dichiarato e codice | 17 |

## Fonti

- `knowledge/strategy_database.json`
- `MQL5/Include/NEXUS_v1/NXS_StrategyProfiles.mqh (NXS_Profile_TF)`
- `MQL5 via contracts/extract_selectors.py (selector_index, interruttori)`
- `server/backtest.py (STRATEGIES)`

`selector_index` e gli interruttori NON sono piu' trascritti: sono derivati dal
codice MQL5 da `contracts/extract_selectors.py`, e `contracts/validate_registry.py`
fallisce se registro e codice divergono.

### Cosa NON e' verificabile da qui

`SOURCE_GAP` — `NEXUS_CORPUS_SEMANTIC_AUDIT_PRELIMINARY_v1.md`, i PDF e i
materiali di corso non sono presenti nel repository. Per le strategie SMC/ICT
manca quindi la definizione d'origine contro cui verificare la fedelta'
concettuale (§7): il confronto possibile e' solo MQL5 ↔ Python.

---

## Matrice di corrispondenza

Legenda: **Sel** indice di isolamento · **TF** timeframe dichiarato
(`—` = non dichiarato, non "qualunque") · **Py** funzione del motore research ·
**Ev** stato dell'evidenza · **Coll** condivide l'implementazione research.

| # | Strategia | Famiglia | Sel | Interruttore MQL5 | TF | Py | Ev | Coll |
|---|---|---|---|---|---|---|---|---|
| 1 | `3COMMAS_BOT` | UNCLASSIFIED | 48 | `InpStrat_3CommasBot`=F | H1 | `—` | UNKNOWN | — |
| 2 | `ADX_RSI` | MOMENTUM | 1 | `InpStrat_ADX_RSI`=T | D1 | `sig_adx_rsi` | **MEASURED** | — |
| 3 | `AMD_CONT` | AMD | 28 | `InpUseStrat_AMD_Cont`=F | M30 | `sig_amd_cont` | UNKNOWN | — |
| 4 | `AMD_REVERSAL` | AMD | 24 | `InpStrat_AMD_Reversal`=T | M15 | `sig_amd_reversal` | UNKNOWN | — |
| 5 | `BAR_UPDN` | UNCLASSIFIED | 43 | `InpStrat_BarUpDn`=F | M15 | `—` | UNKNOWN | — |
| 6 | `BB_SQUEEZE` | VOLATILITY | 12 | `InpStrat_BB_SQUEEZE`=F | D1 | `sig_bb_squeeze` | UNKNOWN | — |
| 7 | `BJORGUM` | LIQUIDITY | 6 | `InpStrat_BJORGUM`=F | H4 | `sig_bjorgum` | **MEASURED** | — |
| 8 | `BOLLINGER` | VOLATILITY | 2 | `InpStrat_BOLLINGER`=T | D1 | `sig_bollinger` | **MEASURED** | — |
| 9 | `BREAKOUT_ACC` | TREND | 9 | `InpStrat_BREAKOUT_ACC`=T | D1 | `sig_breakout_acc` | **MEASURED** | — |
| 10 | `CRT` | UNCLASSIFIED | 38 | `InpUseStrat_CRT`=F | M30 | `sig_crt` | UNKNOWN | — |
| 11 | `DISP_REBAL` | SMC | 35 | `InpUseStrat_DispRebal`=F | H4 | `sig_disp_rebal` | UNKNOWN | — |
| 12 | `ELLIOTT` | PATTERN | 36 | `InpUseStrat_Elliott`=F | H4 | `—` | UNKNOWN | — |
| 13 | `EMA_PULLBACK` | TREND | 11 | `InpStrat_EMA_PULLBACK`=F | H4 | `sig_ema_pullback` | UNKNOWN | — |
| 14 | `FVG_CONT` | SMC | 8 | `InpStrat_FVG_CONT`=F | H4 | `sig_fvg_cont_core` | **MEASURED** | — |
| 15 | `FVG_MIT` | SMC | 19 | `InpStrat_FVG_Mit`=F | H4 | `sig_fvg_mit` | UNKNOWN | — |
| 16 | `FVG_MIT_WINDOW` | UNCLASSIFIED | 39 | `InpStrat_FVG_MIT_WINDOW`=T | H4 | `sig_fvg_mit_window` | UNKNOWN | — |
| 17 | `ICHIMOKU` | TREND | 13 | `InpStrat_ICHIMOKU`=F | H4 | `sig_ichimoku` | UNKNOWN | — |
| 18 | `ICHIMOKU_HULL_MACD` | UNCLASSIFIED | 47 | `InpStrat_IchimokuHull`=F | H4 | `—` | UNKNOWN | — |
| 19 | `IFVG` | SMC | 18 | `InpStrat_IFVG`=F | H4 | `sig_ifvg` | UNKNOWN | — |
| 20 | `JUDAS_SWING` | SESSION | 29 | `InpUseStrat_Judas`=T | — | `sig_judas_swing` | UNKNOWN | — |
| 21 | `LDN_REVERSAL` | SESSION | 30 | `InpUseStrat_LdnReversal`=F | M15 | `sig_ldn_reversal` | UNKNOWN | — |
| 22 | `LEVEL_CONFLUENCE` | UNCLASSIFIED | 50 | `InpStrat_LevelConfluence`=F | M15 | `—` | UNKNOWN | — |
| 23 | `LEVEL_CONFLUENCE_M5` | UNCLASSIFIED | 51 | `InpStrat_LevelConfluenceM5`=F | M5 | `—` | UNKNOWN | — |
| 24 | `LEVEL_REACTION` | UNCLASSIFIED | 52 | `InpStrat_LevelReaction`=F | M15 | `—` | UNKNOWN | — |
| 25 | `LEVEL_REACTION_M5` | UNCLASSIFIED | 53 | `InpStrat_LevelReactionM5`=F | M5 | `—` | UNKNOWN | — |
| 26 | `LIQ_SWEEP` | LIQUIDITY | 7 | `InpStrat_LIQ_SWEEP`=F | D1 | `sig_liq_sweep_ext` | **MEASURED** | — |
| 27 | `LIQ_VOID` | SMC | 34 | `InpUseStrat_LiqVoid`=F | H4 | `sig_fvg_cont_ext` | UNKNOWN | — |
| 28 | `LONDON_BO` | TREND | 10 | `InpStrat_LONDON_BO`=F | H4 | `sig_london_bo` | UNKNOWN | — |
| 29 | `MACD` | MOMENTUM | 3 | `InpStrat_MACD`=F | H4 | `sig_macd` | **MEASURED** | — |
| 30 | `MACD_SMA200` | UNCLASSIFIED | 45 | `InpStrat_MacdSma200`=F | H4 | `—` | UNKNOWN | — |
| 31 | `MALAYSIAN_SNR` | LIQUIDITY | 26 | `InpStrat_MalaysianSNR`=F | M30 | `sig_malaysian_snr` | UNKNOWN | — |
| 32 | `NY_REVERSAL` | SESSION | 31 | `InpUseStrat_NYReversal`=T | — | `sig_ny_reversal` | UNKNOWN | — |
| 33 | `OB_MIT` | SMC | 20 | `InpStrat_OB_Mit`=F | D1 | `sig_ob_mit` | UNKNOWN | — |
| 34 | `ORDER_BLOCK` | SMC | 15 | `InpStrat_ORDER_BLOCK`=F | D1 | `sig_order_block` | UNKNOWN | — |
| 35 | `OTE_CONT` | SMC | 25 | `InpStrat_OTE_Cont`=F | D1 | `sig_ote_cont` | UNKNOWN | — |
| 36 | `PIVOT_WICK` | UNCLASSIFIED | 49 | `InpStrat_PivotWick`=F | M15 | `—` | UNKNOWN | — |
| 37 | `PMAX` | UNCLASSIFIED | 44 | `InpStrat_PMax`=F | H1 | `—` | UNKNOWN | — |
| 38 | `PO3` | AMD | 33 | `InpUseStrat_PO3`=T | — | `sig_po3` | UNKNOWN | — |
| 39 | `RANGE_FADE` | VOLATILITY | 37 | `InpUseStrat_RangeFade`=F | D1 | `sig_range_fade` | UNKNOWN | — |
| 40 | `RSI_DIV` | MOMENTUM | 14 | `InpStrat_RSI_DIV`=F | H1 | `sig_rsi_div` | UNKNOWN | — |
| 41 | `RSI_DIV_PINE` | UNCLASSIFIED | 46 | `InpStrat_RsiDivPine`=F | H1 | `—` | UNKNOWN | — |
| 42 | `SAR` | MOMENTUM | 4 | `InpStrat_SAR`=F | H4 | `sig_sar` | ⚠️ SURROGATE | — |
| 43 | `SH_BMS_RTO` | LIQUIDITY | 21 | `InpStrat_SH_BMS_RTO`=F | D1 | `sig_sh_bms_rto` | UNKNOWN | — |
| 44 | `SH_BMS_RTO_V2` | UNCLASSIFIED | 40 | `InpStrat_SH_BMS_RTO_V2`=F | H1 | `sig_sh_bms_rto_v2` | UNKNOWN | — |
| 45 | `SILVER_BULLET` | SESSION | 23 | `InpStrat_SilverBullet`=F | M15 | `sig_silver_bullet` | UNKNOWN | — |
| 46 | `SMS_BMS_RTO` | LIQUIDITY | 22 | `InpStrat_SMS_BMS_RTO`=T | D1 | `sig_sms_bms_rto` | UNKNOWN | — |
| 47 | `STRUCT_REACT` | LIQUIDITY | 16 | `InpUseStructReact`=T | H4 | `sig_struct_react` | UNKNOWN | — |
| 48 | `SWING_FALSEBREAK` | LIQUIDITY | 41 | `InpStrat_SwingFalseBreak`=T | H1 | `—` | UNKNOWN | — |
| 49 | `THREE_BAR_DELIVERY_BREAK` | LIQUIDITY | 27 | `InpUseStrat_CISD`=F | H4 | `sig_cisd` | UNKNOWN | — |
| 50 | `TSI` | MOMENTUM | 5 | `InpStrat_TSI`=F | D1 | `sig_tsi` | **MEASURED** | — |
| 51 | `TURTLE_SOUP` | LIQUIDITY | 17 | `InpStrat_TurtleSoup`=F | H1 | `sig_turtle_soup` | UNKNOWN | — |
| 52 | `VOLATILITY_BREAKOUT_CONFIRMED` | TREND | 56 | `InpStrat_VolBreakoutConfirmed`=F | H4 | `sig_volatility_breakout_confirmed` | UNKNOWN | — |
| 53 | `WEEKLY_EXP` | SESSION | 32 | `InpUseStrat_WeeklyExp`=T | D1 | `sig_weekly_exp` | UNKNOWN | — |
| 54 | `WICK_SWEEP_RECLAIM` | UNCLASSIFIED | 55 | `InpStrat_WickSweepReclaim`=F | H4 | `—` | ⚠️ SURROGATE | — |
| 55 | `WICK_SWEEP_REV` | UNCLASSIFIED | 54 | `InpStrat_WickSweep`=F | H4 | `—` | UNKNOWN | — |
| 56 | `Z_SCORE_BREAKOUT` | TREND | 42 | `InpStrat_ZScoreBreakout`=T | H1 | `sig_z_score_breakout` | ⚠️ SURROGATE | — |

### Research-only (non live)

`CISD_TRUE`, `CRT_MINSTOP_FILTER`, `DARVAS_BOX`, `DONCHIAN_TURTLE`, `EMA_CROSS_BENCHMARK`, `FVG_CONT_V2`, `IFVG_CHOCH_WINDOW`, `MALAYSIAN_SNR_BREAKOUT`, `MALAYSIAN_SNR_V2_RETEST`, `MALAYSIAN_SNR_V2_RETEST_OUTRANGE`, `MALAYSIAN_SNR_V2_STAGE1`, `MALAYSIAN_SNR_V2_STAGE3`, `NY_REVERSAL_CHOCH_WINDOW`, `ORDER_BLOCK_V2`, `OTE_CONT_V2`, `SAR_ADX20`, `SAR_FLIP`, `SCALP_BB_FADE`, `SCALP_EMA`, `SCALP_RANGE_BRK`, `SCALP_RSI_SNAP`, `SILVER_BULLET_V2`, `SMS_BMS_RTO_CHOCH_WINDOW`, `TSI_EXTREME`, `TURTLE_SOUP_CHOCH`, `TURTLE_SOUP_CHOCH_DBLBODY`, `TURTLE_SOUP_CHOCH_NEAR` — presenti nel motore
Python e nel frontend, assenti dall'EA. Corretto per costruzione.

---

## Conflitti fra stato dichiarato e codice

Il registro descrive uno stato, il codice ne applica un altro. Registrati, non
risolti: la riconciliazione e' una decisione del proprietario.

| Strategia | Default nel codice | Stato nel registro | Disattivabile dalla dashboard |
|---|---|---|---|
| `BB_SQUEEZE` | DISABLED | ACTIVE | ALLOWED |
| `ELLIOTT` | DISABLED | ACTIVE | ALLOWED |
| `EMA_PULLBACK` | DISABLED | ACTIVE | ALLOWED |
| `FVG_CONT` | DISABLED | ACTIVE | ALLOWED |
| `FVG_MIT_WINDOW` | ENABLED | EXPERIMENTAL | BLOCKED |
| `ICHIMOKU` | DISABLED | ACTIVE | ALLOWED |
| `LIQ_SWEEP` | DISABLED | ACTIVE | ALLOWED |
| `LONDON_BO` | DISABLED | ACTIVE | ALLOWED |
| `MACD` | DISABLED | ACTIVE | ALLOWED |
| `MALAYSIAN_SNR` | DISABLED | ACTIVE | ALLOWED |
| `ORDER_BLOCK` | DISABLED | ACTIVE | ALLOWED |
| `OTE_CONT` | DISABLED | ACTIVE | ALLOWED |
| `RSI_DIV` | DISABLED | ACTIVE | ALLOWED |
| `SAR` | DISABLED | ACTIVE | ALLOWED |
| `SH_BMS_RTO` | DISABLED | ACTIVE | ALLOWED |
| `SILVER_BULLET` | DISABLED | ACTIVE | ALLOWED |
| `TSI` | DISABLED | ACTIVE | ALLOWED |

## Collisioni di implementazione

Strategie che condividono la stessa funzione del motore research: in ricerca
producono lo stesso segnale per costruzione. Gli id restano distinti; finche' la
collisione e' `UNRESOLVED`, il gruppo vale **un solo generatore di segnali**.

| Gruppo | Funzione condivisa | Rappresentante | Classificazione |
|---|---|---|---|

## Proxy dichiarati

`proxy_for` e' un'asserzione scritta a mano nel generatore. Accanto, il fatto:
la funzione research usata coincide con quella del bersaglio dichiarato?

| Strategia | Proxy dichiarato di | Funzione usata | Coincide col bersaglio |
|---|---|---|---|
| `LIQ_VOID` | `FVG_CONT` | `sig_fvg_cont_ext` | **no** |
| `LONDON_BO` | `BREAKOUT_ACC` | `sig_london_bo` | **no** |
| `SH_BMS_RTO` | `OB_MIT` | `sig_sh_bms_rto` | **no** |
| `SMS_BMS_RTO` | `OB_MIT` | `sig_sms_bms_rto` | **no** |
| `WEEKLY_EXP` | `BREAKOUT_ACC` | `sig_weekly_exp` | **no** |

## Collegamenti

`docs/NEXUS_STRATEGY_MISMATCH_REPORT.md` ·
`docs/NEXUS_STRATEGY_PRIORITY_MATRIX.md` ·
`docs/NEXUS_STRATEGY_EVIDENCE_PROVENANCE.md`
