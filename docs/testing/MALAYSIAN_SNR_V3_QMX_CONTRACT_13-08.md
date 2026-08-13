# Malaysian SNR V3 - contratto visivo QML, Marriage e QMX

Data: 13 agosto 2026
Stato: research only, strategia live invariata e disabilitata

## Disegni verificati

### Sequence.pdf

- Pagina 10, "The [X] Factor of Trendline": due punti definiscono la
  trendline; il punto successivo coincide con il livello SNR e diventa
  l'entrata. Il testo definisce la confluenza come due o tre elementi che
  convergono nella stessa direzione.
- Pagina 11, "QML SNR + TL": mostra le versioni speculari sell e buy. La
  trendline proiettata incontra il livello QML/SNR nel punto di inversione.
- Pagina 12, "QMX": definisce esplicitamente QMX come `QM + Trendline
  crossing (X)`. I diagrammi sell e buy mostrano il livello SNR/QM, il
  crossing della trendline e una candela `ENGULF` nel POI. Nel diagramma sell
  superiore i contatti sul livello sono numerati 1, 2 e 3.

### My Rare SNR Course 2.pdf

- Pagina 2: trendline impostata come ray right; il primo punto del mercato è
  il primo ancoraggio e il terzo punto è il secondo ancoraggio. Gli ancoraggi
  sono sul corpo: corpo bullish per resistance, corpo bearish per support.
- Pagina 3: il punto decisionale è la confluenza SNR + trendline, con esempi
  simmetrici di reversal sell e buy.
- Pagina 4: distingue angolo basic e divergence.
- Pagine 5-6: mostra Type 1, Type 2, Type 3, QM TL, 666 TL e XR TL.
- Pagine 7-8: il Boom Point è l'incrocio di due trendline di tipo diverso; se
  la linea non è leggibile sullo stesso timeframe la fonte suggerisce di
  scendere di due timeframe.

## Contratto meccanico V3

### QML

Nel motore V2 la sequenza confermata era già una forma causale di QML, ma non
era nominata né misurata esplicitamente:

1. touch e rigetto della zona SNR;
2. break della microstruttura precedente al touch;
3. pullback successivo sul livello strutturale rotto;
4. entrata soltanto alla chiusura del pullback, con fill all'open seguente.

V3 registra ora `QML_CONFIRMED`, `qml_level` e l'evento corrispondente.

### Trendline body-anchored

1. Tutti gli ancoraggi devono essere barre già chiuse.
2. Support trendline: pivot sul body low di una candela bearish.
3. Resistance trendline: pivot sul body high di una candela bullish.
4. Due swing omologhi completati definiscono il ray; non viene usata una
   regressione che adatti retroattivamente la linea.
5. Fra il primo ancoraggio e il segnale nessuna candela può chiudere oltre la
   linea nella direzione che la invalida.
6. Il contatto candidato deve essere temporalmente compatibile con il terzo
   punto e il prezzo proiettato deve incontrare il livello SNR/QML.
7. Nessuna barra successiva al segnale viene letta per confermare i pivot.

### Marriage

Il touch originario della zona SNR è ammesso alla fase di conferma soltanto se
una trendline valida incontra la zona nello stesso punto. Non richiede
obbligatoriamente engulfing perché il manuale 411 mostra anche rejection
grafiche senza una regola testuale unica sulla candela.

### QMX

QMX richiede congiuntamente:

1. la sequenza QML completa, quindi break e retest;
2. una trendline body-anchored valida che attraversa il QML al retest;
3. una candela directional engulfing nel punto di crossing.

Per sell l'engulfing è bearish; per buy è bullish. Il corpo corrente deve
contenere interamente il corpo precedente.

## Parametri non quantificati dalla fonte

I PDF non specificano una distanza massima fra trendline e livello né una
tolleranza numerica per "equally spaced". Per non nascondere questa lacuna,
V3 preregistra soltanto due interpretazioni:

| Variante | Tipo linea | Errore temporale ammesso | Errore prezzo |
|---|---|---:|---:|
| Strict | coerente con la direzione | 0,50 rispetto alla distanza fra ancoraggi | 0,15 ATR |
| Loose | support o resistance | 1,00 | 0,30 ATR |

Questi valori sono parametri di ricerca, non regole attribuite all'autore.

## Diagnostica sul breve M15 già disponibile

| Variante | Trade completi | W/L | PF ECN | Expectancy R | Periodo finale già aperto |
|---|---:|---:|---:|---:|---|
| Baseline QML | 30 | 12/18 | 1,18 | +0,118 | 6 trade, PF 0,40 |
| Marriage loose | 6 | 5/1 | 7,20 | +1,093 | 1 trade, perdita |
| Marriage strict | 2 | 1/1 | 1,12 | +0,075 | 0 trade |
| QMX loose | 2 | 0/2 | 0,00 | -1,070 | 0 trade |
| QMX strict | 0 | 0/0 | - | 0,000 | 0 trade |

Marriage loose è interessante, ma sei operazioni non sono evidenza. QMX
letterale può essere veramente raro oppure la formalizzazione può essere
troppo rigida. Il periodo finale V2 è già stato osservato e non viene trattato
come nuovo holdout V3.

## Acquisizione annuale e test sigillato

È stata predisposta una pipeline Dukascopy bid/ask compatta:

- aggregazione diretta dei tick in M1 e M5 senza salvare miliardi di tick JSON;
- midpoint OHLC più bid/ask di apertura;
- spread open, medio, mediano, p95 e massimo per barra;
- cache atomica per giornata e fallimento completo se anche una sola ora non
  viene acquisita;
- CSV annuali, hash SHA-256, controllo duplicati, ordinamento, allineamento e
  validità OHLC;
- ripresa dal checkpoint dopo interruzioni.

Finestra congelata: 3 gennaio 2024 - 3 gennaio 2025.

Il walk-forward è già preregistrato:

- sviluppo: 0-60%, tre blocchi;
- embargo: 2%;
- validazione: 62-80%;
- embargo: 2%;
- test finale: 82-100%, aperto soltanto se sviluppo e validazione passano;
- costi base: spread storico al fill, commissione 7 USD/lotto round-trip,
  slippage 0,05 USD;
- stress: spread storico x1,5, commissione 10 USD/lotto, slippage 0,15 USD;
- rischio 5% e replay del contratto 0,01 lot / leva 1:500 soltanto dopo il
  superamento del test finale.

La commissione è configurabile: i valori sopra sono scenari dichiarati e
devono essere sostituiti con la specifica del broker scelto.

## Artefatti

- `server/research_scripts/malaysian_snr_confluence.py`
- `server/research_scripts/malaysian_snr_v3_confluence_ablation.py`
- `server/dukascopy_quote_bars.py`
- `server/research_scripts/fetch_dukascopy_low_tf_history.py`
- `server/research_scripts/malaysian_snr_v3_long_walkforward.py`
- `server/tests/test_malaysian_snr_confluence.py`
- `server/tests/test_dukascopy_quote_bars.py`

Verifica corrente: 25 test mirati superati.
