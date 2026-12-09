# Execution Matrix EUR 200 - pilot 05/08

## Protocollo

- Capitale iniziale: EUR 200, interesse composto per trade.
- Rischio base: 0,5%; gamba aggiuntiva: 0,25%; esposizione nominale massima
  della modalita' safe: 0,75%.
- Costi retail su TRAIN e VALIDATION; costi retail e stress sul TEST.
- Finestre cronologiche: TRAIN 60%, VALIDATION 20%, TEST 20%.
- Il TEST viene aperto soltanto per la modalita' scelta sul TRAIN e confermata
  in VALIDATION.
- Gate: PF >= 1, expectancy positiva, drawdown <= 12%, campione minimo e
  capitale finale positivo.

Modalita' confrontate: current, flip, pyramid a prezzo, flip+pyramid,
signal-pyramid e flip+signal-pyramid. Il signal-pyramid aggiunge al massimo
una gamba quando un segnale nella stessa direzione scompare e poi rinasce;
una condizione persistente non accumula size a ogni barra.

## Correzione critica qualita' dati

Il primo pilot e l'artefatto schema 1 sono **invalidi**: ogni processo tentava
Yahoo e, in caso di errore di rete, `sweep.fetch_yahoo` sostituiva
silenziosamente il feed con una serie sintetica. I checkpoint potevano quindi
mescolare sorgenti diverse. `LIQ_VOID 4h`, inizialmente PASS, e' risultato PF
0,96 sul TRAIN quando rieseguito sul dataset congelato.

Correzione schema 2:

- snapshot OHLC reali salvati su disco con SHA-256;
- ricerca in modalita' fail-closed (`require_real_data=True`);
- nessun fallback sintetico ammesso nei risultati di ricerca;
- checkpoint incompatibili invalidati;
- fingerprint della sorgente incluso nelle metriche.

Due processi separati hanno riprodotto per `LIQ_VOID 4h` lo stesso fingerprint
`fcb3c4fea4ed`, 76 trade, PF 0,96, rendimento -1,16% e DD 8,68%.

## Risultato completo schema 2

Sono state valutate tutte le 135 combinazioni con almeno un segnale fresco:

- 133 FAIL;
- 2 BROKER_FAIL;
- 0 PASS realmente eseguibili dal profilo broker da EUR 200.

I due candidati robusti nel modello astratto sono:

- `TSI 1h`, signal-pyramid safe: TRAIN PF 1,17, VALIDATION 1,30,
  TEST 1,27, STRESS 1,12, DD TEST 2,84%, 20 trade. Capitale mediano richiesto
  per rispettare rischio 0,5% con lotto 0,01: EUR 4.835; per rendere
  eseguibili tutte le gambe: EUR 7.297.
- `MACD 4h`, flip: TRAIN PF 1,18, VALIDATION 1,57, TEST 1,45,
  STRESS 1,37, DD TEST 1,60%, 13 trade. Capitale mediano richiesto:
  EUR 11.739; per tutte le gambe: EUR 15.995.

Il risultato dimostra che sbloccare segnali non corregge automaticamente un
edge instabile e che un backtest profittevole in R puo' essere materialmente
ineseguibile su un conto piccolo.

## Limiti ancora aperti

Il profilo broker e' ancora un'ipotesi di ricerca XAUUSD: tick 0,01, valore
tick USD 1 per lotto, contract size 100, lotto minimo/step 0,01 e leva 1:100.
Deve essere sostituito con `SymbolInfo*` del broker reale. Con questo profilo,
partire da EUR 200 richiede un contratto micro/nano sensibilmente piu' piccolo
di 0,01 lotto oppure strategie con stop monetariamente molto piu' stretti,
senza forzarli per adattarsi al capitale.

Artefatto valido: `server/data_cache/execution_matrix_200_all_v2.json`.

## Contratto minimo e indipendenza preliminare

Sweep sul TEST congelato con lo stesso contract size/tick value e volume
minimo variabile:

- `0,01`: 0% delle gambe eseguibili per entrambi i candidati;
- `0,001`: 0% delle gambe eseguibili;
- `0,0001`: 100% delle gambe eseguibili per `TSI 1h` e `MACD 4h`.

Un broker/cent account deve quindi offrire un'esposizione effettiva equivalente
o inferiore a `0,0001` del contratto di riferimento. Il nome del volume da solo
non basta: vanno letti tick value, contract size e volume minimo reali.

Indipendenza sul TEST:

- correlazione dei rendimenti settimanali: -0,218;
- settimane attive contemporaneamente: 60,0%;
- sovrapposizione temporale delle posizioni: 49,2%;
- campioni: 20 trade `TSI`, 13 trade `MACD`.

Verdetto: `INSUFFICIENT_SAMPLE`. La correlazione lineare e' bassa, ma la
sovrapposizione supera il gate del 35% e nessuna strategia raggiunge 30 trade
nel TEST. Non sono ancora dimostrate indipendenti.

Artefatto: `server/data_cache/portfolio_independence_200_v1.json`.

## Storico lungo

Il provider Dukascopy locale ora aggrega giorno per giorno, riprende da
checkpoint e rifiuta intere giornate se una richiesta oraria fallisce. Il
download pubblico tick e' pero' lento attraverso il proxy. E' disponibile
anche un provider CSV fail-closed con hash del contenuto e controlli su header,
duplicati, OHLC e campione minimo, pensato per export TradingCore/TradingView
o broker. Questo e' il percorso preferito per importare rapidamente i tre anni
gia' disponibili all'utente.

## GOLD: rischio base 5% e leva 1:500

Su richiesta dell'utente e' stato aggiunto uno scenario separato solo GOLD:
capitale EUR 200, leva 1:500, rischio nominale da 1% a 5%, contratto XAUUSD
100 oz, tick 0,01/USD 1 per lotto e volume minimo/step ipotetico 0,001. Il
replay applica realmente il volume step, puo' forzare il minimo e impedisce
che il rischio aggregato delle gambe superi il 5% del capitale del trade.

La leva 1:500 riduce il margine, non il PnL allo stop. Con volume 0,01 il
lotto resta troppo grande per EUR 200; il profilo 0,001 e' quindi un requisito
di ricerca ancora da verificare sul broker reale.

Risultato broker-aware a rischio nominale 5%:

- `TSI 1h`: TRAIN DD 40,08%; TEST +10,60%, DD 24,58%, STRESS PF 1,03;
  Monte Carlo 100 trade: 11,1% di probabilita' di perdere almeno meta'
  account e DD mediano 42,3%. `REJECT_SAFETY`.
- `MACD 4h`: TRAIN DD 32,49%; TEST +11,93%, DD 11,27%, STRESS PF 1,36;
  Monte Carlo: 0,3% di probabilita' di perdere almeno meta' account e DD
  mediano 25,7%. Fallisce comunque il gate TRAIN DD <= 30%:
  `REJECT_SAFETY`.

Massimo rischio preliminare che rispetta i gate di sopravvivenza nello
scenario 0,001/1:500:

- `TSI 1h`: 3% nominale; rischio reale TEST mediano 2,328%, massimo 3,236%,
  TEST +8,53%, DD 13,83%, TRAIN DD 23,75%, ma solo 20 trade TEST.
- `MACD 4h`: 4% nominale; rischio reale TEST mediano 3,042%, massimo 3,877%,
  TEST +9,64%, DD 9,03%, TRAIN DD 27,07%, ma solo 13 trade TEST.

Entrambi restano `PROVISIONAL_INSUFFICIENT_SAMPLE`: non sono configurazioni
live. La quantizzazione e' materiale: su `MACD 4h`, richieste nominali tra 1%
e 3% producono quasi lo stesso rischio reale perche' il volume viene forzato
a 0,001. Il prossimo gate richiede storico GOLD piu' lungo e le specifiche
`SymbolInfo*` del broker effettivo.

Artefatto: `server/data_cache/gold_risk_sweep_v1.json`.

## Matrice completa GOLD al 5% / leva 1:500

La seconda passata ha incluso tutte le 135 combinazioni con almeno un segnale
fresco, per 40 strategie distinte e sei modalita' di esecuzione. Il replay
usa volume minimo/step 0,001 e rischio reale aggregato massimo 5% per trade.
Tutti i dati provengono dai quattro snapshot congelati; nessuna sorgente
sintetica e nessuna coppia strategia/timeframe duplicata.

Risultato: 0 PASS su 135 combinazioni con il gate DD <= 30%.

- 2 combinazioni hanno raggiunto il TEST ma hanno perso fuori campione:
  `LONDON_BO 4h` TEST -17,00%, PF 0,64; `SCALP_EMA 4h` TEST
  -21,93%, PF 0,66.
- 10 combinazioni sono state fermate in VALIDATION.
- 6 combinazioni sono state fermate per drawdown TRAIN sopra 30%.
- 58 combinazioni avevano PF TRAIN sotto 1.
- 59 combinazioni non raggiungevano 20 trade TRAIN.

Il risultato non contraddice la diagnostica mirata su `MACD 4h` e `TSI 1h`:
quella diagnostica ha aperto tutte le finestre per misurare il rischio dei due
candidati gia' selezionati allo 0,5%. Nella nuova selezione cieca al 5%, invece,
`MACD 4h` viene correttamente fermato sul TRAIN per DD 32,49% e `TSI 1h`
per DD sopra 30%, senza usare il TEST per salvarli.

Artefatto: `server/data_cache/gold_all_strategies_5_v1.json`.
