# 11. Backtest Capability Matrix

## Classification

The Python engine in `server/backtest.py` is a **RESEARCH_SIMULATOR**.

It is not currently a digital twin or live-validation source of truth.

## Evidence

The code explicitly describes strategy logic as Python re-implementations rather than 1:1 MQL5 copies.

## Capability matrix

| Capability | Live EA | Python research engine | Parity |
|---|---:|---:|---|
| Individual strategy signals | Yes | Yes, partly proxy-based | Approximate |
| InstitutionalCore aggregation | Yes | No | Missing |
| Strategy Chain | Yes | No | Missing |
| Multi-position portfolio | Yes | No; single global position | Missing |
| Grid Recovery | Yes | No | Missing |
| Pyramiding | Yes | Price-triggered and fresh-signal variants, limited shared-position model | Approximate |
| Split management | Yes | Limited/general exits | Missing/approximate |
| Dynamic sizing by broker contract | Yes | Research `BrokerSpec`, per-leg volume rounding and sequential broker replay | Partial |
| Margin/leverage | Broker-aware | Explicit research profiles, aggregate margin check and configurable leverage; broker `SymbolInfo*` import still missing | Partial |
| Spread/commission/slippage/swap | Live broker | Partial (31/07): optional `spread_price` (converted to R per-trade, once per round-trip), `commission_r` (flat R cost), `slippage_price` (applied on market-style fills — entry always, exit only for SL/TIME, never TP) — all default 0.0 (unchanged behavior unless set). Spread/slippage are FIXED, not session/volatility-aware (real XAUUSD spread widens in thin Asia liquidity and around news — not modeled). No swap/rollover cost for overnight holds. | Approximate |
| Full protection pipeline | Yes/partial wiring | No | Missing |
| News and correlation gates | Present live | No | Missing |
| Floating drawdown | Live | No; closed-equity only | Missing |
| Intrabar order sequencing | Broker/ticks | SL-first bar assumption | Approximate |
| Signal-to-fill timing | First executable broker tick after signal | Historical `same_close`; opt-in `next_open` uses the next bar open and manages that full bar | Approximate, improved for bar-close strategies |
| True HTF filter | Multiple live systems | Same-TF SMA approximation | Approximate |
| End-of-data liquidation | N/A live | Open position may remain | Defect |
| Unknown strategy handling | Registry-dependent | Silent fallback to ADX_RSI | Defect |
| Synthetic data | N/A | Allowed only for non-research compatibility; research scripts require frozen real snapshots | Explicit/fail-closed |

## Metric caveats

- reported “Sharpe” is based on trade R mean/std and is closer to SQN-like behavior than time-series Sharpe;
- profit factor can be null with no losses;
- constant positive-R series can produce zero due to zero standard deviation;
- drawdown ignores open-position floating loss;
- base PnL is modeled from R × risk money; the optional broker replay can
  recompute it from per-leg net R, tick value, contract volume, volume step,
  margin and a total-risk cap, but it is not yet wired to live `SymbolInfo*`;
- MAE/MFE (`mae_r`/`mfe_r` per trade, added 31/07) are tracked from bar
  high/low while a position is open, on the ORIGINAL risk distance (not a
  moved BE/trailing stop). MAE alone is not diagnostic for SL-exit trades:
  it is tautologically ~1R for any trade that exits on a stop (the stop
  price, by definition, requires ~1R of adverse movement to be touched) —
  a design mistake caught by inspecting real output before it shipped as a
  claimed insight, fixed same day. The useful summary field is
  `avg_loss_mfe_r` / `near_miss_loss_pct`: how far losing trades moved in
  favor before reversing, which does distinguish "nearly a winner, got
  stopped by a reversal" from "wrong from the start."

## Strategy parity caveats

Several research strategies map to proxies. Additional `SCALP_*` strategies exist only in Python. Elliott and live strategy coverage are not fully aligned.

`ORDER_BLOCK` e il percorso base NXR-off di `OB_MIT` ora usano nel registro
research soltanto il core single-timeframe causale. Il precedente `choch_ext`
non era il trend H1 fisso
del live (su D1 aggregava verso un TF ancora superiore) ed e' mantenuto solo
come challenger esplicito. Il gate H1 vero e `NXS_SMCReactionOK` restano
missing sul campione D1 decennale e non possono essere dichiarati in parita'.
Con NXR acceso, OB_MIT cambia contratto (zone M15/H1 e trigger M15): il motore
research D1 non lo implementa e non deve usare i risultati del base come proxy.

`FVG_CONT` non usa piu' `choch_ext` come falsa parita': su H4 quella serie e'
un aggregato x4 (circa H16), mentre il live legge una struttura H1 fissa, cioe'
un contesto **inferiore** al timeframe di ingresso. Il registro research usa
ora soltanto gap causale + parte OHLC del gate reazione. L'H1 esatto e il veto
`g_reaction` globale sono dichiarati separatamente. Il challenger con vero
contesto D1 passa TRAIN/validation ma fallisce il TEST; la forma live H1 resta
non validabile finche' non esiste uno storico H1 lungo allineato all'H4.

`FVG_MIT` separa ora la condizione chiusa dalla condizione di fill. Nel base
MQL il rigetto e' la D1 precedente, mentre il BID deve visitare la zona nella
D1 successiva. Il vecchio Python usava high/low della stessa candela per
entrambi gli eventi. `STRATEGY_ENTRY_GATES_ALWAYS` valuta ora il prezzo soltanto
quando il fill e' disponibile: con `next_open` riproduce in modo causale il
solo snapshot all'apertura. I rientri successivi nella stessa D1 richiedono
M15; dedurli dal range D1 non permetterebbe di ordinare entry, SL e TP. Il path
NXR-on resta inoltre distinto (zone persistenti M15/H1 e reaction M15).

`IFVG` usa ora la stessa mappa temporale del base MQL: sulla barra Pine chiusa,
shift1 è la barra corrente e gli shift2/4 sono `[1]`/`[3]`. Il vecchio Pine
era una H4 in ritardo. Il funnel mostra che il blocco base non è l'EMA200:
319 gap producono 16 invalidazioni con reazione, ma il CHoCH obbligatorio sulla
stessa barra ne lascia una. Le varianti stateful H4 aumentano la frequenza ma
quelle con campione TRAIN sufficiente non superano PF1. NXR non è dedotto da
questo proxy: richiede dati pluriennali M15/H1/M5 allineati.

## Required UI language

The frontend must label results as:

- `Research simulation`;
- data source (`Yahoo`, `Stooq`, `Synthetic`);
- parity level;
- ignored live features;
- exact engine version and configuration hash.

## Evolution path

1. Correct defects: unknown strategy error, force end liquidation, explicit data provenance.
2. Add realistic cost and broker model.
3. Add event-driven multi-position simulation.
4. Share strategy contracts and fixtures with EA.
5. Build targeted parity tests for selected strategies.
6. Only then introduce a separately named `Broker-Aware Validation Engine`.
