# Audit sequenziale delle strategie XAUUSD

## Regola operativa

Si lavora su una strategia alla volta. Un risultato negativo non viene
nascosto e non autorizza a saltare alla configurazione successiva: prima si
classifica la causa tra difetto di fedelta', segnali bloccati, edge assente,
gestione sbagliata, fragilita' ai costi o impossibilita' di esecuzione sul
conto da 200 EUR.

Il rischio non crea edge. Lo sweep 1-5% viene eseguito solo dopo che la
strategia ha superato i controlli di segnale, edge e holdout.

## Fasi obbligatorie per ogni strategia

1. Contratto e parita': confronto MQL5, Python, Pine e scheda strategia.
2. Challenger web: 2-4 varianti definite da fonti originali o studi; la fonte
   propone la regola ma non vale come prova di performance su XAUUSD.
3. Censimento segnali: condizione persistente, eventi freschi, trade aperti e
   ogni motivo di blocco, senza doppi conteggi.
4. Edge nudo: rischio 1%, costi retail, analisi BUY/SELL e per regime.
5. Ricerca gestione: griglia piccola e dichiarata prima, solo sul TRAIN.
6. Gate VALIDATION: se fallisce, il TEST non viene aperto.
7. TEST e stress costi: il TEST misura, non seleziona.
8. Eseguibilita': volume minimo/step, tick value, margine e rischio effettivo
   per un saldo iniziale di 200 EUR con ipotesi 1:500.
9. Sweep rischio e Monte Carlo: 1-5% solo sui profili sopravvissuti.

Le "gare" tra strategie iniziano soltanto dopo gli audit individuali. La gara
usa metriche normalizzate e non puo' ripescare una strategia che ha fallito
fedelta', validation o fattibilita' broker.

## Ordine congelato

MACD, TSI, SCALP_EMA, SCALP_BB_FADE, SCALP_RSI_SNAP, SCALP_RANGE_BRK,
EMA_PULLBACK, RSI_DIV, BREAKOUT_ACC, ADX_RSI, BOLLINGER, BB_SQUEEZE,
ICHIMOKU, LONDON_BO, RANGE_FADE, SAR, BJORGUM, ORDER_BLOCK, OB_MIT,
FVG_CONT, FVG_MIT, IFVG, LIQ_SWEEP, TURTLE_SOUP, STRUCT_REACT,
MALAYSIAN_SNR, OTE_CONT, DISP_REBAL, THREE_BAR_DELIVERY_BREAK, WEEKLY_EXP,
LIQ_VOID, SH_BMS_RTO, SMS_BMS_RTO, AMD_CONT, AMD_REVERSAL, JUDAS_SWING,
LDN_REVERSAL, NY_REVERSAL, PO3, SILVER_BULLET, ELLIOTT.

ELLIOTT e' inclusa esplicitamente ma parte bloccata: il registro live la
dichiara, mentre il motore research non ha ancora un'implementazione. In
questo modo "tutte" significa davvero l'intera unione, non solo cio' che il
motore riesce gia' a eseguire.

## Avanzamento al 13/08/2026

Completati 24 audit su 41. Dopo `LIQ_SWEEP`, `MALAYSIAN_SNR` e' stata anticipata
su richiesta esplicita senza cambiare l'ordine congelato delle altre strategie.
Il suo audit fonte ha trovato un difetto di contratto nei tre motori e nessun
edge nelle varianti riducibili al solo H4; resta disabilitata in attesa del test
completo Daily/H4 -> H1/M15 su storico M15 lungo. Dettaglio:
`docs/testing/MALAYSIAN_SNR_SOURCE_CONTRACT_13-08.md`.
