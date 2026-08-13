---
type: note
domain: trading
status: rejected_validation
tags: [trading, nexus-ea, strategia, audit-staged]
strategia: FVG_MIT
created: 2026-07-12
updated: 2026-08-06
---

# Strategia: FVG_MIT

## Contratto reale

Il percorso base (`InpNXR_Enable=false`) ricostruisce un FVG D1 a eta fissa
con shift 7/5. Richiede una candela D1 chiusa nella direzione attesa con corpo
maggiore di 0,35 ATR; durante la D1 successiva il BID deve entrare nella zona.
SL oltre il bordo lontano di 0,4 ATR, TP fisso a 2,5 ATR dall'entry, profilo
EMA200 e trailing 2,5 ATR dopo +1 ATR.

Il percorso `NXR ON` non e' lo stesso segnale: mantiene zone M15/H1
persistenti, valuta una reaction M15 chiusa e usa SL/TP strutturali.

## Correzione 06/08

Il precedente proxy Python mescolava due eventi: usava il range della stessa
D1 sia come rigetto sia come BID della giornata seguente. Il motore ora separa
il segnale chiuso dal gate sul prezzo di ingresso e, su D1, riproduce soltanto
il next-open senza look-ahead. Il Pine usa uno stop-limit confinato alla zona nella sola
D1 seguente e dichiara il limite intrabar.

## Audit staged XAUUSD D1

- Dataset congelato: 2.500 D1, 2016-08-23 / 2026-08-05.
- TRAIN: 60%; VALIDATION: 20%; TEST: 20% sigillato.
- Base open-only: 18 trade, PF 0,82, expectancy -0,154R.
- Miglior segnale TRAIN: zona stateful con penetrazione CE e rejection-close,
  35 trade, PF 2,26, expectancy +1,131R.
- Miglior gestione TRAIN: target 3 ATR.
- VALIDATION: 12 trade, PF 0,75, expectancy -0,249R.
- TEST: non aperto, perche la validation ha fallito.

## Blocchi

Su 940 zone a eta fissa, 230 superano il rigetto. Solo 43 hanno il next open
nella zona; altre 45 toccano la zona piu tardi nella D1. Queste ultime non si
possono eseguire fedelmente con sole OHLC D1, perche manca l'ordine intrabar di
entry, SL e TP. Per il path NXR serve storico M15 pluriennale allineato a H1.

## Decisione

Disabilitata in produzione. La variante stateful resta una ipotesi di ricerca,
non sostituisce il contratto live perche ha fallito la validation. Broker gate,
conto da 200 EUR e rischio 5% non vengono aperti.

## Collegamenti

[[MOC - Trading]] - [[MOC - Strategie]] - [[NEXUS EA - Ricerca Esterna e Test A-B per Strategia]]
