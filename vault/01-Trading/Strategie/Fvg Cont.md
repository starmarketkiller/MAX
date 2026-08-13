---
type: note
domain: trading
status: active
tags: [trading, nexus-ea, strategia]
strategia: FVG_CONT
created: 2026-07-12
updated: 2026-08-06
---

# Strategia: FVG_CONT

## Tipo
SMC/continuazione

## Trigger meccanico
Gap H4 a 3 candele (shift MQL 1 contro 3) + struttura H1 fissa + reazione
direzionale della barra chiusa; il profilo aggiunge EMA200 H4.

## Configurazione attuale (v2.5.0)
- **Timeframe**: H4
- **SL**: 1.0× ATR · **TP**: 4.5× ATR
- **Filtro HTF**: True
- **Trailing**: largo (corre)
- **Rischio per trade**: 0.4%
- **Abilitata nell'EA**: No, in pausa dopo audit causale del 06/08

## Risultati (build v2.4.8, stessa config di quella sopra)
- **3 mesi**: 443 setup, 15W/21L/2BE, WR 41.7%, expR +0.090, **PF 1.42**
- **3 anni**: 142 setup, 10W/12L/6BE, WR 45.5%, expR -0.009, **PF 0.97**

## Risultati (backtest 10y segmentato v2.5.0, 5 anni affidabili 2019-2023)
198 trade totali. R per anno: 2019 **-5.7** · 2020 -1.1 · 2021 +1.9 · 2022
+1.9 · 2023 +0.7. **Somma -2.3R — 3 anni su 5 positivi**, trascinata da un
2019 molto negativo; dal 2021 in poi è positiva 3 anni di fila. Dettaglio:
[[NEXUS EA - Backtest 10Y Segmentato - Analisi]].

## Stato
❌ NON VALIDATA nel complesso. Confermato sui 10 segmenti: **440 trade
totali** (il campione più grande del Blocco 2), ma solo 2 dei 10 anni OK,
gli altri CRITICA/DEBOLE — un campione ampio che smentisce stabilmente,
non un caso di dati insufficienti.

## Audit causale staged 06/08

Il research precedente non misurava il contratto live: `choch_ext` aggregava
H4 x4 (circa H16) ma veniva chiamato trend H1; inoltre mancava la reazione
obbligatoria. Corretti anche Pine (current/[2], non [1]/[3]) e trailing live,
che usava ATR M15 sulle posizioni H4/D1.

Tra sei forme congelate, il vero challenger HTF D1 vince il TRAIN con 51
trade, PF 1,61 e +0,526R; passa VALIDATION con 25 trade, PF 1,27 e +0,255R,
ma fallisce il TEST sigillato: 21 trade, PF 0,67 e -0,297R; stress PF 0,63.
La forma production H1 fa PF 1,75 su soli 22 trade recenti marzo-agosto 2026,
gia' appartenenti agli holdout: indizio non selezionabile. Live e rischio 5%
restano chiusi finche' non esiste storico H1 lungo.

## Test A/B 16/07 (Blocco 2): il sito mostra un edge che MT5 reale non conferma — pattern MACD-like
Testata la config reale del profilo (SL1.0/TP4.5, HTF ON) su più timeframe
sul motore sito — dove FVG_CONT è codice reale, non proxy:

| TF | Trade | PF | DD% | Net |
|---|---|---|---|---|
| 1d | 180 | 1.54 | 17.58 | +8.051 |
| **4h (= TF profilo attuale)** | 126 | **1.62** | 15.46 | **+7.500** |
| 1h | 133 | 1.15 | 16.3 | +1.546 |

Aggiungendo un filtro di corpo (0.4×ATR) il DD migliora leggermente ma il
PF resta sostanzialmente invariato — non la leva giusta qui.

**Il sito mostra un edge solido e consistente su ogni timeframe testato**,
compreso quello nativo (H4, PF1.62, 126 trade — campione ampio). Ma i
**440 trade reali su MT5 sono negativi nella maggioranza degli anni**. Non
è il pattern "campione piccolo sul sito, non replicabile" — qui il sito ha
un campione grande e un edge stabile, eppure MT5 lo smentisce. È lo stesso
pattern già visto per MACD ([[NEXUS EA - Principi]] #6): segnale e
esecuzione MT5 divergono così tanto che il sospetto principale è
**l'esecuzione** (spread reali, sizing, interazione con gli altri gate),
non il trigger stesso. Nessun cambio di codice qui — servirebbe un test
isolato MT5 con logging su spread/sizing per ogni trade, stesso approccio
raccomandato per MACD.

## Fix storico 16/07, superato dall'audit 06/08
Applicata la teoria interna/esterna dell'utente: il filtro EMA50 (proxy
locale di trend) è stato **sostituito** — non solo affiancato — dal trend
H1 (`g_structH1`, mai letta da nessuna strategia prima
d'ora). Config reale del profilo (H4+HTF): **PF 1.45→2.07, DD
18.31%→12.48%**, campione ridotto di ~40% (139→83 trade). Applicato sia
al sito (`sig_fvg_cont_ext`) sia a MQL5 (`NXS_Strat_FVG`). Questi numeri sono
ora **invalidati come prova di parita'**: H1 e' lower-TF rispetto a H4, mentre
la serie Python era circa H16. Restano storia della modifica, non evidenza.

## Note


## Collegamenti
[[MOC - Trading]] · [[MOC - Strategie]] · [[NEXUS EA - Screening Strategie (sito 10y)]] · [[NEXUS EA - Lezione Overfitting 3Y]] · [[NEXUS EA - Backtest 10Y Segmentato - Analisi]] · [[Macd]]
