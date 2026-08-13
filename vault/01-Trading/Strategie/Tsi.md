---
type: note
domain: trading
status: active
tags: [trading, nexus-ea, strategia]
strategia: TSI
created: 2026-07-12
updated: 2026-07-15
---

# Strategia: TSI

## Tipo
Momentum

## Trigger meccanico
Vero True Strength Index di Blau: doppio EMA del momentum / doppio EMA del
valore assoluto del momentum (25/13), crossover con signal EMA 7. Il profilo
D1 applica inoltre il filtro prezzo/EMA200.

La vecchia nota sul proxy RSI/EMA era riferita a una versione precedente: il
trigger è stato sostituito col TSI reale il 17/07.

## Configurazione attuale (v2.5.0)
- **Timeframe**: D1
- **SL**: 1.5× ATR · **TP**: 4.5× ATR
- **Filtro HTF**: True
- **Trailing**: stretto (incassa presto)
- **Rischio per trade**: 0.5%
- **Abilitata nell'EA**: Sì

## Risultati (build v2.4.8, CONFIG PRECEDENTE (diversa da quella sopra))
- **3 mesi**: 0 trade eseguiti in questo build. (1780 setup rilevati ma nessuno eseguito — strategia disabilitata/bloccata)
- **3 anni**: 0 trade eseguiti in questo build. (1355 setup rilevati ma nessuno eseguito — strategia disabilitata/bloccata)

## Risultati (backtest 10y segmentato v2.5.0, 5 anni affidabili 2019-2023)
539 trade totali — ora esegue davvero (era 0 trade in v2.4.8). R per anno:
2019 -2.3 · 2020 -2.1 · 2021 -1.3 · 2022 -1.2 · 2023 +1.1. **Somma -5.8R — 1
anno su 5 positivo (solo 2023)**. Dettaglio:
[[NEXUS EA - Backtest 10Y Segmentato - Analisi]].

## Stato
⏳ PENDING — la riabilitazione ha funzionato dal punto di vista dell'esecuzione
(539 trade, campione ampio) ma il segnale resta negativo in 4 anni su 5,
con un miglioramento solo nell'ultimo anno da monitorare.

## Audit sequenziale 06/08

Corrette tre divergenze operative prima del test: warm-up Python di 75 barre,
signal EMA inizializzata da zero come la state machine MQL5, stato MQL5
protetto dal mixing D1/H4/H1 e bootstrap storico al riavvio (prima TSI restava
muta per circa 75 nuove barre D1 dopo ogni init).

Ricerca web: baseline, zero-line, cross allineato allo zero e SD_TSI 39/5/5.
SD_TSI è l'unica positiva sul TRAIN (33 trade, PF 1.86, +0.415R) senza ATR
trailing overlay. Fallisce però VALIDATION (6 trade, PF 0.81, -0.102R),
quindi il TEST non è stato aperto. Il trailing live approssimato peggiora il
TRAIN a PF 0.87. Stato audit: **REJECTED_VALIDATION_EDGE**, nessuna promozione.

## Note


## Collegamenti
[[MOC - Trading]] · [[MOC - Strategie]] · [[NEXUS EA - Screening Strategie (sito 10y)]] · [[NEXUS EA - Lezione Overfitting 3Y]] · [[NEXUS EA - Backtest 10Y Segmentato - Analisi]] · [[NEXUS EA - Audit Fedeltà Trigger (tutte le 37 strategie)]]
