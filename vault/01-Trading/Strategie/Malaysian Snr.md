---
type: note
domain: trading
status: research
tags: [trading, nexus-ea, strategia, source-audit]
strategia: MALAYSIAN_SNR
created: 2026-07-12
updated: 2026-08-13
---

# Strategia: MALAYSIAN_SNR

## Tesi

La linea close->open all'origine dell'impulso e' una POI credibile e coincide
con le reazioni mostrate nei manuali e negli esempi dell'utente. Non e' pero'
un segnale autonomo: il setup completo richiede storyline HTF e conferma
strutturale H1/M15.

## Stato attuale

- **Abilitata nell'EA**: no, disattivata il 13/08/2026.
- **Motivo**: il legacy D1/H4, il proxy del sito e il Pine implementano tre
  contratti diversi; nessuno replica il metodo fonte completo.
- **Rischio reale**: non autorizzato; il 5% resta chiuso.
- **Prossimo gate**: almeno tre anni di M15 XAUUSD con resampling causale su
  H1/H4/D1/W1 e conferma broker/MT5.

## Audit fonte 13/08/2026

TRAIN H4 05/11/2024-19/11/2025, rischio 1%, fill next-open e costi retail:

| Variante | Trade | PF | Expectancy |
|---|---:|---:|---:|
| Proxy sito, estremi 20 chiusure | 105 | 0,99 | +0,003R |
| A/V close-open, primo wick | 89 | 0,78 | -0,160R |
| A/V close-open, wick 1-3 | 112 | 0,67 | -0,254R |
| GAP impulso >=1 ATR, primo wick | 16 | 0,38 | -0,561R |
| GAP impulso + storyline proxy | 10 | 0,19 | -0,811R |
| GAP impulso + engulfing | 6 | 0,79 | -0,158R |
| GAP flip + primo wick | 7 | 0,28 | -0,694R |

Nessuna variante fonte ha superato il TRAIN; VALIDATION e TEST non sono stati
aperti. Il risultato non prova che il setup MTF sia debole: prova che la linea
HTF senza la conferma LTF non basta.

## Contratto corretto da costruire

`Weekly/Daily storyline -> Daily/H4 close-open impulse POI -> H1/M15
sweep/rejection -> break of structure -> pullback/QML -> entry next-open`

SL oltre sweep/POI, target sulla liquidita' opposta; profili 2R/3R/5R scelti
solo sul TRAIN. Primo retest e retest fino al terzo restano challenger separati
per il conflitto tra le fonti.

## Collegamenti

[[NEXUS EA - Fonte MSNR SMC ICT (Yanu Emmanuel)]] ·
[[NEXUS EA - Setup Buy-Sell — Framework]] ·
`docs/testing/MALAYSIAN_SNR_SOURCE_CONTRACT_13-08.md`
