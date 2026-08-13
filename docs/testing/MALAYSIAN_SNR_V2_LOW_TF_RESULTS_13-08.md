# Malaysian SNR V2 — risultati XAUUSD sui timeframe bassi

Data: 13 agosto 2026
Stato: **research only — non abilitare nel motore live**

## Verdetto

La Malaysian SNR produce molti più segnali sui timeframe bassi, ma il
vantaggio osservato è ancora troppo debole e instabile per l'uso reale.

- La gerarchia più promettente è **SNR H1 -> conferma M15**, variante
  `flip_confirmed`.
- Su M15 esiste un piccolo edge lordo e, nel campione completo, anche con il
  preset ECN ottimistico; il test finale separato però fallisce nettamente.
- Su M5 l'edge lordo è più piccolo e i costi lo cancellano.
- Su M1 anche varianti positive senza costi diventano negative già con il
  preset ECN. Il campione M1 è troppo breve per qualunque promozione.
- Aumentare il numero dei trade rimuovendo i blocchi di posizione peggiora la
  qualità. I trade mancanti non sono tutti opportunità perse.

## Contratto implementato dai disegni

Il laboratorio usa il timeframe in senso relativo, come mostrato nei PDF:

1. zona SNR fresca sul timeframe di setup;
2. Classic, GAP e Flip sono famiglie distinte;
3. un Flip richiede la rottura completa del corpo attraverso la zona;
4. il prezzo deve tornare alla zona con wick/rejection;
5. la variante confermata richiede break della struttura LTF e pullback;
6. il segnale nasce solo a candela chiusa e il fill avviene all'open seguente;
7. stop strutturale oltre zona/estremo del touch, target espresso in R.

Rapporti testati:

- H1 setup -> M15 esecuzione;
- M30 setup -> M5 esecuzione;
- M15 setup -> M1 esecuzione.

## Dati disponibili

| Rapporto | Barre | Copertura | Qualità | Limite principale |
|---|---:|---:|---|---|
| H1 -> M15 | 2.499 | 37,15 giorni | 0 duplicati, 0 righe live/disallineate, 0 OHLC invalidi | solo circa cinque settimane |
| M30 -> M5 | 2.499 | 13,07 giorni | 0 duplicati, 0 righe live/disallineate, 0 OHLC invalidi | solo circa due settimane |
| M15 -> M1 | 2.498 | 1,82 giorni | 0 duplicati dopo pulizia, 0 OHLC invalidi | soltanto due giornate parziali |

Le barre live restituite dal provider sono state rimosse prima dei test: una
barra disallineata su M15, una su M5 e un minuto duplicato su M1. Gli snapshot
sono congelati e identificati da hash negli artefatti.

## Matrice iniziale con costi retail

RR 2, rischio 1%, fill alla barra successiva.

| Rapporto | Variante migliore per qualità/campione | Trade | PF | Expectancy R | Rendimento | Max DD |
|---|---|---:|---:|---:|---:|---:|
| H1 -> M15 | Flip confirmed | 23 | 0,95 | -0,026 | -0,84% | 4,33% |
| M30 -> M5 | Flip confirmed | 21 | 0,77 | -0,143 | -3,13% | 4,26% |

Le altre varianti dirette aprono più operazioni, ma sono nettamente peggiori.
Per esempio, su M15 `flip_direct` apre 77 trade con PF 0,41; su M5 ne apre 72
con PF 0,26. Il problema non è quindi semplicemente “pochi trade”.

## Sensibilità ai costi

| Rapporto / variante | Trade | PF senza costi | Exp. R | PF ECN | Exp. R | PF retail | Exp. R |
|---|---:|---:|---:|---:|---:|---:|---:|
| H1 -> M15, Flip confirmed | 23 | 1,32 | +0,183 | 1,17 | +0,111 | 0,95 | -0,026 |
| M30 -> M5, Flip confirmed | 21 | 1,35 | +0,173 | 1,10 | +0,064 | 0,77 | -0,143 |
| M30 -> M5, GAP confirmed | 3 | 3,21 | +0,123 | 1,68 | +0,067 | 0,68 | -0,050 |

Il preset ECN non include la commissione reale per lotto e rappresenta quindi
un limite superiore ottimistico. Prima di usare questi risultati serve il
modello esatto del broker: spread variabile, commissione, slippage, contract
size, minimum lot e stop level.

## Taratura H1 -> M15

La geometria è stata scelta soltanto sui quattro blocchi di sviluppo, usando
162 combinazioni. Configurazione selezionata:

- famiglia: Flip con breakout + pullback;
- line buffer: 0,05 ATR;
- wick minima: 0,05 della candela;
- structure lookback: 5 barre;
- tolleranza pullback: 0,05 ATR;
- stop buffer: 0,30 ATR;
- target: 2R;
- nessun filtro di sessione.

Risultati ECN sui quattro blocchi di sviluppo:

| Blocco | Trade | PF | Expectancy R | Rendimento | Max DD |
|---|---:|---:|---:|---:|---:|
| 1 | 6 | 1,81 | +0,435 | +2,57% | 3,17% |
| 2 | 4 | 2,87 | +0,627 | +2,50% | 1,08% |
| 3 | 7 | 1,13 | +0,089 | +0,57% | 3,15% |
| 4 | 5 | 1,06 | +0,038 | +0,15% | 2,36% |

Totale sviluppo: 22 trade, tutti e quattro i blocchi positivi, expectancy
pesata +0,270R.

### Test finale separato

| Costi | Trade | W/L | PF | Expectancy R | Rendimento | Max DD |
|---|---:|---:|---:|---:|---:|---:|
| ECN | 6 | 1 / 5 | 0,40 | -0,478 | -2,88% | 3,28% |
| Retail | 6 | 1 / 5 | 0,32 | -0,618 | -3,69% | 3,88% |

Il gate finale fallisce. La configurazione non può essere promossa.

### Forma delle perdite finali

- Le quattro operazioni originate da zone Classic hanno perso tutte.
- Le due originate da zone GAP hanno prodotto una vittoria e una perdita.
- Questa separazione **non** giustifica l'esclusione delle zone Classic: nei
  blocchi di sviluppo esse avevano 19 trade e +4,41R netti ECN.
- Nessuna delle cinque perdite aveva MFE sotto 0,25R; due erano salite almeno
  a +0,5R prima di invertire. Non è soltanto un problema di stop stretto.
- Le tre perdite London del tratto finale non bastano per creare un filtro di
  sessione: London era positiva nello sviluppo.

La lettura corretta è un cambio di regime più un campione finale troppo corto,
non una nuova regola da estrarre a posteriori.

## Cosa blocca i trade

Con la geometria selezionata, sull'intero M15 vengono generati 43 eventi e ne
diventano trade 30. È stata testata l'apertura di più segnali senza cambiare la
definizione SNR:

| Esecuzione ECN | Trade | Eventi non aperti (limite superiore) | PF | Expectancy R |
|---|---:|---:|---:|---:|
| Max hold 48 barre, no flip | 30 | 13 | 1,18 | +0,118 |
| Max hold 48, flip opposto | 39 | 4 | 0,81 | -0,117 |
| Max hold 24, no flip | 33 | 10 | 0,72 | -0,157 |
| Max hold 12, no flip | 39 | 4 | 0,55 | -0,235 |

Conclusione: una posizione già aperta blocca alcuni segnali, ma sbloccarli
abbassa il profit factor e rende negativa l'expectancy. Il comportamento da
conservare nel prossimo test è 48 barre / 12 ore, senza flip automatico.

## Diagnostico M15 -> M1

Il feed contiene soltanto 1,82 giorni; i numeri sono esclusivamente indicativi.

| Variante | Trade | PF senza costi | Exp. R | PF ECN | Exp. R | PF retail | Exp. R |
|---|---:|---:|---:|---:|---:|---:|---:|
| Classic confirmed | 3 | 1,27 | +0,147 | 0,81 | -0,123 | 0,35 | -0,633 |
| Flip confirmed | 8 | 0,97 | -0,010 | 0,61 | -0,287 | 0,25 | -0,815 |
| Flip direct | 20 | 1,23 | +0,137 | 0,45 | -0,523 | 0,09 | -1,775 |

M1 aumenta la frequenza, ma gli stop più piccoli trasformano spread e
slippage in una quota enorme del rischio. Non è utilizzabile finché non viene
modellato il costo del broker sul singolo trade e non si acquisisce uno
storico M1 molto più lungo.

## Rischio 5%

La configurazione M15 selezionata, rigiocata sull'intero campione con costi ECN
e rischio 5%, produce +11,43% ma con max drawdown 27,47%. Questo numero include
il periodo usato per scegliere i parametri e il test finale fallisce: è soltanto
una diagnostica di sizing, non evidenza per usare il 5% reale.

## Prossimo gate corretto

1. Acquisire almeno 12 mesi di XAUUSD M1/M5 da un feed broker/tick con spread
   e commissioni reali; 24-36 mesi sono preferibili.
2. Congelare prima le nuove date e non toccarle durante lo sviluppo.
3. Aggiungere come ablation preregistrata la confluenza QML/QMX/trendline
   mostrata nei disegni, senza renderla obbligatoria a priori.
4. Ripetere walk-forward per regime e sessione, con embargo tra sviluppo e
   test e Monte Carlo sull'ordine dei trade.
5. Valutare il rischio 5% solo dopo expectancy positiva sui periodi mai visti,
   costi broker reali e drawdown compatibile con un conto da 200 euro.

## Artefatti riproducibili

- `server/research_scripts/malaysian_snr_v2_low_tf.py`
- `server/research_scripts/malaysian_snr_v2_low_tf_costs.py`
- `server/research_scripts/malaysian_snr_v2_m15_tuning.py`
- `server/research_scripts/malaysian_snr_v2_m15_final_diagnostic.py`
- `server/research_scripts/malaysian_snr_v2_m15_execution_ablation.py`
- `server/research_scripts/malaysian_snr_v2_m1_diagnostic.py`
- `server/data_cache/malaysian_snr_v2_low_tf_v1.json`
- `server/data_cache/malaysian_snr_v2_low_tf_costs_v1.json`
- `server/data_cache/malaysian_snr_v2_m15_tuning_v1.json`
- `server/data_cache/malaysian_snr_v2_m15_final_diagnostic_v1.json`
- `server/data_cache/malaysian_snr_v2_m15_execution_ablation_v1.json`
- `server/data_cache/malaysian_snr_v2_m1_diagnostic_v1.json`

Verifica automatica: 18 test Malaysian SNR superati, inclusi i contratti
causali H1->M15, M30->M5 e M15->M1.
