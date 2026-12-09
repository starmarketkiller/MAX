# Catalogo challenger esterni

Le fonti esterne servono a definire regole candidate. Nessun risultato viene
trasferito a XAUUSD senza TRAIN, VALIDATION, TEST, stress costi e fattibilita'
broker nello stesso motore.

## TSI

Fonte formula e crossover: [thinkorswim TrueStrengthIndex](https://toslc.thinkorswim.com/center/reference/Tech-Indicators/studies-library/T-U/TrueStrengthIndex.html).

Fonte Slope Divergence: [In phase with the market, Active Trader, 2002](https://www.surinotes.com/research/articles/TSI_ActiveTrader0902.pdf).

Challenger congelati:

- TSI 25/13 con attraversamento della linea zero;
- TSI 25/13/7, crossover accettato solo sopra zero per BUY e sotto zero per SELL;
- TSI 39/5/5 con SD_TSI 39/13/3 e doppia EMA prezzo 39/13: pendenze concordi.

Esito XAUUSD D1 del 06/08: SD_TSI vince il TRAIN (33 trade, PF 1.86,
+0.415R), ma fallisce VALIDATION (6 trade, PF 0.81, -0.102R). TEST non
aperto. Le altre tre varianti hanno PF TRAIN sotto 1.

## MACD

Fonte specifica GOLD: [Kang, 2026, Journal of Risk and Financial Management](https://www.mdpi.com/1911-8074/19/3/192).

Lo studio analizza XAU/USD con signal-line crossover e trova gruppi di
parametri migliori soprattutto con fast 5-9, slow 19-22 o 33-40 e signal
20-28 o 37-40. Il paper usa la signal EMA, mentre MT5 iMACD usa SMA: saranno
challenger distinti, non una sostituzione silenziosa del MACD NEXUS.

Centroidi pre-dichiarati da verificare su D1 e, separatamente, H4:

- 7/20/24;
- 7/36/24;
- 7/36/38.

Fonte alternativa lag/costi informativi: [Ehlers e Way, Zero Lag](https://community.portfolio123.com/uploads/short-url/aSLzTZZtPgee9wv0RhSGdB2SlH6.pdf).
Il filtro error-correcting puo' anticipare la media ma introduce un trade-off
tra lag e rumore; il paper stesso richiede una soglia per ridurre whipsaw.

Una variante volume-price-adjusted recente ha risultati out-of-sample su
indici USA, non sul gold: [VP-MACD, arXiv 2026](https://arxiv.org/abs/2604.26063).
Resta in attesa finche' non abbiamo volume affidabile del futures/target
broker; il volume Yahoo/spot non va trattato come equivalente.

## SCALP_EMA

Fonti:

- Batten et al., *Does intraday technical trading have predictive power in
  precious metal markets?*: i parametri standard non mostrano potere
  predittivo; nella ricerca estesa alcune combinazioni Gold funzionano e i
  parametri piu' lunghi risultano mediamente migliori.
  <https://doi.org/10.1016/j.intfin.2017.06.005>
- Lin, Chen e Huang, *Profits from technical analysis: an empirical evidence
  of precious metal markets*: dopo data-snooping, non-synchronous trading e
  costi, nessuna delle 7.846 regole produce profitto economico robusto.
  <https://www.businessperspectives.org/index.php/journals?controller=pdfview&item_id=3730&task=download>
- Jin et al., *Performance of intraday technical trading in China's gold
  market*: l'edge intraday non persiste dopo data-snooping, costi, condizioni
  di mercato e frequenza di ribilanciamento.
  <https://doi.org/10.1016/j.intfin.2021.101481>
- Bhatti, preprint SSRN su VWAP + EMA50/EMA200 M15: challenger esplorativo,
  non implementato perche' richiede volume affidabile e session VWAP.
  <https://ssrn.com/abstract=6650958>

Challenger congelati prima del run H4 proxy:

- baseline EMA 5/9 + EMA20 + RSI7;
- ablation EMA 5/9 + EMA20 senza RSI;
- ipotesi piu' lenta EMA 10/30 + EMA100;
- ipotesi piu' lenta EMA 20/50 + EMA200.

Esito: l'ablation senza RSI vince marginalmente sul TRAIN e supera la
VALIDATION, ma fallisce il TEST sigillato (19 trade, PF 0,17, expectancy
-0,754R, ritorno -13,45% a rischio 1%; stress PF 0,16). Le varianti piu'
lente non superano il gate TRAIN a campione sufficiente. Il test e' soltanto
un proxy H4: SCALP_EMA resta research-only e manca uno storico lungo M15/M30.

## SCALP_BB_FADE

Fonte primaria: [regole ufficiali di John Bollinger](https://www.bollingerbands.com/bollinger-band-rules).
Le regole ricordano che un tag della banda non e' un segnale, che il prezzo puo'
camminare lungo una banda nei trend e che, per mantenere un contenimento
coerente, 10 periodi usa circa 1,9 deviazioni e 50 periodi circa 2,1.

Challenger congelati:

- implementazione NEXUS 20/2, che confronta anche il close precedente con la
  banda corrente;
- vero rientro 20/2, con banda precedente e corrente distinte;
- vero rientro 10/1,9;
- vero rientro 50/2,1;
- vero rientro 20/2 limitato ad ADX sotto 25.

E' stato testato anche il contratto di uscita coerente con la descrizione della
strategia: target statico alla SMA centrale nota all'ingresso, con SL a 1 o
1,5 ATR. Sul proxy XAUUSD H4 il 50/2,1 vince il TRAIN con gestione ATR storica
(34 trade, PF 1,25, +0,162R), ma fallisce la VALIDATION (14 trade, PF 0,50,
-0,404R). Il target alla media e' negativo gia' sul TRAIN. TEST non aperto.
I segnali bloccati sono 10 su 76 (13,2%): non sono il problema dominante.

## SCALP_RSI_SNAP

Fonti: [RSI di Wilder e soglie 30/70](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/RSI),
[failure swing RSI](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/relative-strength-index-rsi)
e [RSI2 di Connors con SMA200](https://chartschool.stockcharts.com/table-of-contents/trading-strategies-and-models/trading-strategies/rsi-2).

Challenger congelati: RSI7 NEXUS 20/80, vero attraversamento RSI7 20/80,
RSI14 30/70 di Wilder, RSI2 10/90 nella direzione della SMA200 e failure
swing RSI14. Sul proxy XAUUSD H4 i primi quattro sono negativi. Il failure
swing ha TRAIN PF 1,57 e +0,303R, ma soltanto 26 trade contro il minimo di
30: nessuna gestione o finestra holdout e' stata aperta. BUY e SELL sono
anche molto asimmetrici (6 BUY tutti positivi, 20 SELL a -0,058R), quindi il
risultato resta un'ipotesi, non un edge. I segnali bloccati sono 19 su 100.

## SCALP_RANGE_BRK

Fonti: [regole Turtle originali](https://www.tradingwithrayner.com/wp-content/uploads/2014/11/OriginalTurtleRules.pdf),
[riepilogo dei sistemi 20/55 e delle uscite 10/20](https://www.theturtletrader.com/turtle-trading-rules/)
e [studio long-horizon sul trend following nei commodity futures](https://doi.org/10.1016/j.jbankfin.2009.08.004).

Challenger congelati: breakout NEXUS 12 barre con corpo 0,4 ATR, versione
rapida a 8 barre, 20 barre con filtro corpo, Donchian 20 senza filtro e
Donchian 55 senza filtro. Sono state confrontate anche le gestioni Turtle con
SL 2 ATR e uscita sul canale opposto a 10 o 20 barre.

Sul proxy XAUUSD H4 il Donchian 55 con gestione ATR storica vince il TRAIN
(45 trade, PF 1,26, +0,160R). La VALIDATION e' positiva (12 trade, PF 3,65,
+0,958R), ma non raggiunge il minimo di 15 trade: TEST non aperto. L'uscita
Turtle a 20 barre e' positiva ma inammissibile gia' sul TRAIN per numerosita'
(27 trade). Il 49,1% dei segnali freschi e' bloccato, 92 su 108 nella stessa
direzione: la piramidazione resta una fase successiva, non viene usata per
selezionare o salvare l'edge base.

## EMA_PULLBACK

Fonti primarie: [studio sulle regole intraday a media mobile nei metalli
preziosi](https://doi.org/10.1016/j.intfin.2017.06.005), [modello sistematico
trend-following su futures](https://doi.org/10.3390/jrfm12030111) e [preprint
XAUUSD con regime EMA200, pullback EMA50 e uscita dinamica](https://ssrn.com/abstract=6650958).
Il preprint e' usato soltanto come fonte di regole: la sua VWAP di sessione e
le esclusioni news non sono riproducibili sul dataset H4 privo di volume.

Prima del test e' stata corretta una divergenza di fedelta': il Python cercava
l'impulso nelle barre 1-11, includendo la stessa barra immediatamente prima
del pullback, mentre l'EA e il contratto dichiarato usano le barre 2-12.
Un test automatico ora fissa entrambi gli estremi della finestra.

Challenger congelati: NEXUS raw EMA20/50; profilo live EMA20/50 con gate
EMA200; ipotesi piu' lenta EMA40/100 con EMA200; ablation EMA50/200 del
modello pubblicato. Tutti sono positivi sul TRAIN XAUUSD H4 a rischio 1%, ma
nessuno raggiunge il minimo di 30 trade: raw 26/PF 1,15/+0,113R; live
20/PF 1,19/+0,136R; 40/100 15/PF 1,13/+0,091R; 50/200 16/PF 1,01/+0,021R.
Gestione, VALIDATION e TEST non sono stati aperti.

L'audit di esecuzione del profilo live conta 85 segnali freschi, 35 aperture,
35 blocchi per posizione gia' aperta e 15 blocchi EMA200 (58,8% complessivo).
Il dato e' conservativo perche' il diagnostico non simula il trailing live,
che potrebbe liberare prima alcune posizioni. LONA espone 9.262 barre H4 dal
2020, ma il piano collegato rifiuta l'esecuzione intraday; il D1 non viene
usato come sostituto. Verdetto: pausa per campione TRAIN insufficiente, non
bocciatura dell'edge.

## RSI_DIV

La parita' EA/Python e' corretta, ma il contratto live non identifica veri
swing: confronta prezzo e RSI della barra corrente con quelli di esattamente
7 barre prima. La definizione pubblica di divergenza richiede invece prezzo e
indicatore in direzioni opposte e avverte di non usarla isolatamente:
[TradingView RSI Divergence](https://www.tradingview.com/support/solutions/43000589127-rsi-divergence-indicator/).
Come controllo contro il data mining e' stato mantenuto anche lo [studio su
8.061 regole nei futures, incluso il Gold](https://doi.org/10.1016/j.ijforecast.2010.09.001).

Challenger congelati: live lag 7 con soglie 40/60; lag 14 con 35/65; pivot di
prezzo confermati 2+2 e 3+3; pivot RSI confermati 2+2. I pivot emettono il
segnale soltanto dopo le barre destre, quindi non usano dati futuri. Sono stati
testati sull'H1 canonico (02/03/2026-05/08/2026) e su H4 come sensibilita'
temporale, non come sostituzione del contratto live.

La baseline live H1 vince il TRAIN con 46 trade, PF 1,15 e +0,143R; il pivot
prezzo 2+2 e' migliore per trade ma ha solo 14 osservazioni. Le altre forme
non superano insieme edge e numerosita'. La gestione canonica senza overlay
resta la migliore; il trailing live porta il TRAIN a PF 0,50 e -0,346R.
In VALIDATION la baseline scende a 22 trade, PF 0,79 e -0,165R: TEST non
aperto. Su H4 la stessa baseline e' nettamente negativa (53 trade, PF 0,57,
-0,433R), ulteriore segnale di fragilita'. I blocchi sono 22 su 93 segnali
freschi H1 (23,7%): non sono la causa dominante. Verdetto: rifiutata in
VALIDATION; nessuno sweep rischio 5%.

## BREAKOUT_ACC

La parita' del segnale EA/Python e' verificata: le chiusure Python `i/i-1`
corrispondono agli shift MQL5 1/2 e il range Python `i-21..i-2` agli shift
3..22. E' stata pero' eliminata dall'audit D1 l'assunzione ottimistica di
entrare allo stesso close che genera il segnale: la nuova modalita'
`next_open` entra all'open successivo e gestisce anche quella barra.

Fonti: [Original Turtle Rules](https://www.tradingwithrayner.com/wp-content/uploads/2014/11/OriginalTurtleRules.pdf),
[definizione Donchian 20](https://www.tradingview.com/support/solutions/43000502253-donchian-channels-dc/),
[replica accademica 20/10 e 55/20](https://open.uct.ac.za/handle/11427/21754)
e [test negativo delle channel breakout anche sul COMEX Gold](https://research.bond.edu.au/en/publications/profitability-of-trading-rules-in-futures-markets/).
Le fonti Turtle dimostrano la famiglia di regole, non trasferiscono l'edge:
il sistema originale era intraday, su futures e diversificato.

Challenger congelati: NEXUS 20 barre con due chiusure di accettazione;
Donchian 20 e 55 a una chiusura; 55 barre con due chiusure. Sul TRAIN D1
2016-2022 circa, con ingresso `next_open`, la forma NEXUS e' negativa
(67 trade, PF 0,87, -0,101R); il vecchio fill allo stesso close la faceva
apparire quasi flat (PF 0,97). Vince Donchian 55 a una chiusura: 42 trade,
PF 1,33 e +0,331R con gestione canonica.

Tra le gestioni predefinite, il profilo EMA200 + trailing 2,5 ATR attivato a
1 ATR sale a TRAIN PF 1,46. L'EMA200 non e' pero' la fonte dell'edge: senza
trailing il PF e' 1,32 contro 1,33 raw, mentre il diagnostico blocca 26
segnali. In totale il profilo live apre 88 di 162 eventi freschi: 48 restano
bloccati da posizione gia' aperta, tutti nella stessa direzione, e 26 dal
gate EMA200.

La VALIDATION aggregata supera il gate minimo con 16 trade, PF 1,23 e
+0,222R, ma e' fragile: 15 BUY hanno expectancy -0,047R e l'intero vantaggio
deriva da un solo SELL a +4,27R. Il TEST e lo stress sono forti (14 trade,
PF 4,83/4,49), ma restano sotto il minimo di 15 trade. Verdetto: pausa per
campione TEST insufficiente; nessuna fattibilita' broker o sweep al 5% finche'
un'estensione storica indipendente non replica il profilo.

## ADX_RSI

La parita' del segnale live e' stata verificata dopo una correzione necessaria
nel motore: il seed ADX Wilder cade ora all'indice `2p-1`, include tutti i DX
previsti e conserva anche `+DI/-DI`. Le definizioni vengono da
[iADX MQL5](https://www.mql5.com/en/docs/indicators/iadx), dalla guida
[Directional Movement di Fidelity](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/DMI)
e dalle [fasce RSI di Fidelity](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/RSI).

I segnali congelati sul TRAIN D1 sono: baseline NEXUS ADX20; soglia
Wilder 25; stato direzionale `+DI/-DI`; crossover DI con ADX25; ablation senza
RSI. Nessuno supera il gate di edge. La baseline produce 62 trade, PF 0,91 e
-0,053R; gli short sono nettamente negativi (-0,346R). La rimozione del gate
RSI aumenta i trade a 68 ma peggiora PF a 0,88, quindi non e' il filtro RSI a
nascondere una strategia profittevole. Anche gli altri challenger hanno PF
fra 0 e 0,74.

Il breakdown TRAIN mostrava inizialmente BUY positivi dentro il portafoglio
long/short. E' stata quindi congelata, prima di aprire qualunque holdout, una
singola ablation long-only. Il risultato autonomo e' pero' 37 trade, PF 0,95 e
-0,010R: rimuovendo gli short si liberano ulteriori BUY che prima erano
bloccati dalla posizione singola e l'apparente edge direzionale scompare.

Sul dataset completo la baseline genera 179 eventi freschi ma apre 72 trade:
107 eventi arrivano durante una posizione gia' aperta. Il gate EMA200 blocca
altri 24 eventi, ma l'assenza di edge e' gia' visibile senza quel gate.
Verdetto: rifiutata sul TRAIN; VALIDATION, TEST, fattibilita' broker e rischio
5% restano sigillati.

## BOLLINGER

La logica live e' fedele tra MQL5 e Python: SMA20, deviazione standard di
popolazione, bande a 2 deviazioni e rientro confrontando ogni close con la
banda dello stesso shift. L'audit usa fill all'open seguente. Le varianti
derivano dalle [regole originali di John Bollinger](https://www.bollingerbands.com/bollinger-band-rules),
dalla sua [definizione tecnica](https://www.bollingerbands.com/bollinger-bands),
da [%b di TradingView](https://www.tradingview.com/support/solutions/43000501971-bollinger-bands-b-b/)
e dalla [guida Fidelity](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/bollinger-bands).
Sono stati congelati rientri 20/2, 10/1,9 e 50/2,1, rientro con trend EMA200 e
breakout di continuazione 20/2. Nessuno e' profittevole long/short sul TRAIN;
la baseline fa 91 trade, PF 0,84 e -0,119R. Il problema non sono i blocchi:
138 di 140 eventi freschi vengono aperti.

Il breakdown TRAIN identifica gli short come causa principale (-0,351R). Una
ablation long-only, congelata con holdout ancora chiusi, fa 42 trade, PF 1,17.
La migliore gestione TRAIN e' SL 1 ATR con target dinamico alla banda opposta:
36 trade, PF 1,44 e +0,368R. Il trailing globale live 1,5 ATR distrugge invece
questa forma gia' sul TRAIN (PF 0,90).

La VALIDATION e' positiva (7 trade, PF 3,59 e +1,769R), ma non raggiunge il
minimo di 15 trade. Verdetto: pausa per campione validation insufficiente;
TEST, fattibilita' broker e rischio 5% restano sigillati.

## BB_SQUEEZE

Il motore research non rappresentava la strategia live: usava larghezza quasi
minima su 40 barre piu' breakout del canale prezzo a 20 barre. E' stato
sostituito con la macchina a stati MQL5: percentile della BandWidth su 150
barre, soglia 20%, almeno 5 barre consecutive, larghezza in espansione, close
fuori banda e un solo segnale per episodio. Le fonti di controllo sono le
[regole di John Bollinger](https://www.bollingerbands.com/bollinger-band-rules),
la [BandWidth di TradingView](https://www.tradingview.com/support/solutions/43000501972-bollinger-bandwidth-bbw/)
e la [Band Width di Fidelity](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/bollinger-band-width).

Il vecchio proxy dava sul TRAIN solo 3 trade e PF 1,68, numero privo di valore
statistico e riferito alla logica sbagliata. Il contratto live corretto produce
17 trade, PF 0,69 e -0,314R. Le quattro alternative congelate (durata minima
3, percentile 30, breakout entro 3 barre dal rilascio, contrazione profonda su
125 barre) hanno 16-24 trade e PF 0,55-0,86: nessuna mostra edge.

Il funnel completo spiega la bassa frequenza: su 2.500 barre restano appena 30
segnali (16 BUY, 14 SELL). Tuttavia il motore apre 29 dei 30 eventi, quindi i
blocchi di esecuzione non sono la causa della performance negativa. La
strategia e' gia' disabilitata dal profilo di produzione. Verdetto: rifiutata
sul TRAIN; holdout e rischio restano sigillati.

## ICHIMOKU

Il contratto H4 9/26/52 e' allineato tra Python, MQL5 e Pine: la nuvola
visualizzata usa gli span grezzi di 26 barre prima, mentre Tenkan e Kijun sono
correnti. Le fonti sono [iIchimoku MQL5](https://www.mql5.com/en/docs/indicators/iichimoku),
[Ichimoku Cloud TradingView](https://www.tradingview.com/support/solutions/43000589152-ichimoku-cloud/),
[Technical Ratings TradingView](https://www.tradingview.com/support/solutions/43000614331-technical-ratings/)
e la [guida Fidelity](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/ichimoku-cloud).

Sul TRAIN H4 sono stati confrontati il breakout Kumo live, l'ablation senza
conferma Tenkan/Kijun, la conferma colore cloud, il crossover Tenkan/Kijun
fuori cloud, lo stato completo ufficiale e il live long-only. Vince lo stato
completo trasformato in evento: 36 trade, PF 1,98 e +0,748R. Il gate EMA200
selezionato sul TRAIN lascia 35 trade e porta PF a 2,08; blocca pochissimo
questa variante. Un'uscita Kijun resta positiva ma inferiore (PF 1,81).

La VALIDATION e' positiva con PF 2,29 e +0,899R, ma conta 14 trade contro il
minimo 15. Il TEST non viene aperto. Inoltre il trailing globale live 1,5 ATR
trasforma il profilo vincente in TRAIN PF 0,55: la strategia, oggi disabilitata
in produzione, non deve essere riattivata con quell'overlay. Verdetto: pausa
per campione validation insufficiente; broker e rischio 5% restano chiusi.

## LONDON_BO

L'audit di fedelta' ha trovato un blocco live grave. Il profilo usava D1:
durante il gate orario di Londra l'EA confrontava quindi la candela daily
precedente con il range asiatico corrente. Inoltre il range dichiarato
00:00-07:00 includeva erroneamente anche la barra M15 delle 07:00. Il profilo
e' stato corretto a H1 e la finestra a `[00:00,07:00)`. H4 non e' usato come
sostituto perche' una candela puo' attraversare il confine Asia/Londra.

Le varianti sono state congelate usando la [guida alla sessione Londra di
IG](https://www.ig.com/en-ch/learn-to-trade/ig-academy/a-look-at-forex-trading-strategies/trading-the-london-session),
la [guida breakout OANDA](https://www.oanda.com/eu-cz/blog/breakout-trading-strategy),
lo [studio ORB dell'Universita' di Umea](https://swopec.hhs.se/umnees/abs/umnees0845.htm),
lo [studio sui range break FX della LSE](https://researchonline.lse.ac.uk/119184/)
e il [TORB su futures](https://doi.org/10.1109/ACCESS.2019.2899177). Le
performance pubblicate non vengono trasferite al Gold: le fonti servono solo
per definire regole verificabili.

Sul TRAIN H1 marzo-giugno 2026, il live corretto produce 26 trade, PF 0,88 ed
expectancy -0,099R. Primo cross, filtro qualita', prime ore di Londra, contrazione del
range asiatico e retest restano tutti negativi; il migliore raggiunge PF 0,96.
Il diagnostico apre 40 di 47 eventi freschi senza EMA200: i trade bloccati non
sono la causa del fallimento.

Il breakdown scoperto dopo il TRAIN mostra BUY a -0,761R e SELL a +0,672R.
La verifica sell-only resta positiva (12 trade, PF 1,76), ma e' post-hoc e
troppo piccola: VALIDATION e TEST restano sigillati finche' uno storico H1
nuovo e piu' lungo non la conferma come ipotesi preregistrata. La strategia e'
stata disattivata nel profilo reale. Verdetto: rifiutata sul TRAIN; nessun
test broker o rischio 5%.

## RANGE_FADE

Il vecchio motore non testava questa strategia: `RANGE_FADE` era un alias di
`sig_bollinger`. Nel vero MQL5 e' invece una macchina a stati indipendente:
40 barre di range, ADX sotto 20 persistente sul 70% della finestra, stabilita'
delle due meta', almeno due tocchi per bordo, occupazione 30-70% intorno al
midpoint, nessun breakout accettato e infine rigetto del bordo. Anche SL e TP
sono strutturali: stop oltre il bordo di 0,4 ATR e target al piu' vicino fra
midpoint e 2R. Python, test e registro SL/TP sono stati corretti.

I challenger congelati usano la [Directional Movement di Fidelity](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/DMI),
il [Choppiness Index ufficiale di TradingView](https://www.tradingview.com/support/solutions/43000501980-choppiness-index-chop/),
le [soglie RSI di Fidelity](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/RSI)
e la [guida OANDA ai falsi breakout](https://www.oanda.com/eu-cz/blog/breakout-trading-strategy).
Sono stati confrontati live, gate ADX/ampiezza piu' rilassati e piu' severi,
CHOP 61,8 al posto dell'ADX, conferma RSI e conferma CLV.

Il risultato chiarisce la scarsita' dei trade: su 2.500 barre D1 (circa dieci
anni) il vero live genera soltanto 2 segnali e il diagnostico li apre entrambi.
I blocchi dominanti sono interni: 1.873 fallimenti ADX, 333 dei tocchi e 204
della stabilita' d'ampiezza. Sul TRAIN il live ha un solo trade, perdente;
nessun challenger preregistrato mostra edge.

Dopo il funnel sono state misurate tre ablation non selezionabili. Togliere
solo ADX lascia 3 trade con PF 0,37. La forma quasi spogliata (niente ADX,
drift 100%, un solo tocco) arriva a 44 trade ma resta nettamente negativa:
PF 0,52 e -0,404R. Quindi non c'e' un edge nascosto dai gate da liberare.
Verdetto: rifiutata sul TRAIN e disattivata nel profilo reale; holdout,
fattibilita' broker e rischio 5% restano chiusi.

## SAR

Il contratto MQL5 H4 non usa il classico evento di inversione: emette una
condizione persistente ogni volta che il SAR e' sotto/sopra il close e le
EMA9/21 sono allineate. Python replica questa semantica e i parametri standard
0,02/0,20 documentati da [iSAR MQL5](https://www.mql5.com/en/docs/indicators/isar),
ma resta un limite esplicito: non e' ancora disponibile un export del buffer
iSAR MT5 per confrontare i valori numerici barra per barra.

Le varianti sono state congelate usando la [strategia Parabolic SAR di
TradingView](https://www.tradingview.com/support/solutions/43000645065-parabolic-sar-strategy/),
che entra soltanto al cambio di lato, e la [guida PSAR di
Fidelity](https://www.fidelity.com/learning-center/trading-investing/technical-analysis/technical-indicator-guide/PSAR),
che descrive il sistema stop-and-reverse, i default Wilder e il rischio di
whipsaw nei mercati laterali. Sono stati confrontati stato live, flip puro,
flip con EMA9/21, stato con ADX25 e due sole sensibilita' 0,01/0,10 e
0,04/0,40. Le fonti definiscono regole, non dimostrano edge sul Gold.

La forma live produce molti trade ma fallisce il TRAIN: 93 trade, PF 0,94 e
-0,028R. BUY e SELL spiegano la media: i 63 BUY sono positivi (+0,188R), i 30
SELL nettamente negativi (-0,480R). Non e' un effetto del fill: il vecchio
same-close resta a PF 0,94. Sul dataset completo il segnale crea 152 eventi
freschi; 76 vengono aperti e 76 arrivano durante una posizione gia' aperta.
Il gate EMA200 riduce ulteriormente gli ingressi a 56, quindi i blocchi esistono
ma non trasformano il contratto live in una strategia profittevole.

Vince sul solo TRAIN il flip SAR confermato da EMA9/21. Con gestione statica
SL 2 ATR / TP 3 ATR registra 36 trade, PF 1,54 e +0,261R; trailing live e
stop-and-reverse sono inferiori. La VALIDATION e' positiva (10 trade, PF 7,00,
+0,799R), ma non raggiunge il minimo di 15. TEST non aperto. La forma live e'
stata disattivata e il challenger resta preregistrato in attesa di uno storico
H4 indipendente piu' lungo; fattibilita' broker e rischio 5% restano chiusi.

## BJORGUM

Il contratto MQL5/Python usa il close appena terminato e gli estremi delle 30
barre precedenti: compra se il close resta entro 0,5 ATR dal minimo, vende se
resta entro 0,5 ATR dal massimo. L'audit ha trovato una barra intera di ritardo
nello script Pine (`close[1]` e offset 2..31); e' stato corretto a `close` e
offset 1..30, così l'ordine all'open successivo coincide con gli altri motori.

Il nome live copriva solo un bounce generico, non le tre forme descritte
dall'[indicatore originale Bjorgum Key Levels](https://www.tradingview.com/script/CapG3ivf-Bjorgum-Key-Levels/):
breakout, false breakout/trap e backcheck. Sono state congelate anche una
conferma di rigetto dalla [Pivot Reversal Strategy di TradingView](https://www.tradingview.com/support/solutions/43000594526-pivot-reversal-strategy/)
e una forma multi-bounce basata sullo [studio empirico dei livelli di supporto
e resistenza](https://arxiv.org/abs/2101.07410). Sono regole causali
semplificate e verificabili; nessuna performance esterna e' trasferita al Gold.

Il bounce live fallisce il TRAIN H4: 74 trade, PF 0,75 e -0,176R. Produce 221
eventi freschi sul dataset completo e ne apre 110; 111 arrivano durante una
posizione, quasi sempre nella stessa direzione. I blocchi dimezzano le aperture,
ma non spiegano l'edge negativo. Anche rigetto, multi-bounce, trap e backcheck
falliscono. Vince invece il breakout del livello con corpo minimo: 49 trade,
PF 1,19 con gestione canonica.

Sul solo TRAIN la gestione SL 1 ATR / TP 2 ATR porta il breakout a 59 trade,
PF 1,47 e +0,288R. La VALIDATION passa con 18 trade e PF 1,80; il TEST sigillato
passa con 16 trade, PF 1,74 e +0,421R; lo stress costi resta a PF 1,61. Il
trailing live fallisce nettamente (PF 0,60), quindi non va trasferito.

Il gate successivo su 200 EUR e leva 1:500 mostra che il 5% supera le soglie di
ricerca solo con contratto Gold da 100 oz e volume minimo/step 0,001: replay
TRAIN DD 29,87%, TEST DD 12,42%, stress PF 1,49. La Monte Carlo bootstrap su
100 trade stima 0,4% di probabilita' di perdere meta' conto, ma 61,8% di
superare il 25% di drawdown. Con lotto minimo 0,01 nessun trade TEST e'
dimensionabile al 5%: il rischio minimo sarebbe circa 18,5-24,8%. Il vecchio
bounce e' stato disattivato; il breakout resta un **pass provvisorio research**
finche' non arrivano export `SymbolInfo` del broker e storico H4 indipendente
piu' lungo.

## ORDER_BLOCK

L'audit del contratto ha corretto quattro fonti di falsi risultati: il
displacement era anticipato di una barra; in assenza della candela opposta il
motore inventava una zona sul body dell'impulso; invalidazione e rejection
usavano la candela corrente anziche' la precedente chiusa; infine il registro
chiamava “H1” un CHOCH sintetico del timeframe corrente moltiplicato per
quattro. Il core ora segue la macchina a stati MQL in modo causale; il touch
live BID resta approssimato dal range della barra e l'ingresso avviene
all'open seguente.

Le forme congelate derivano dall'[Order Blocks open source con BOS e retest](https://www.tradingview.com/script/GecN34Qq-Order-Blocks/),
dall'[OB open source con filtro FVG](https://www.tradingview.com/script/6olBWOE2-TehThomas-Order-Blocks/)
e dal confronto pubblico fra [zona body/full-range e confluente FVG](https://www.tradingview.com/script/tArXwIQK-OB-FVG-Volume-Profile-Confluence/).
Sono stati confrontati core body-zone, displacement 1,5 ATR, zona full-range,
mitigazione al midpoint, rejection pin/CLV e confluente FVG. Una variante
volume non e' stata ammessa: il feed spot congelato non contiene volume broker
affidabile. Le fonti definiscono regole, non trasferiscono performance.

Il funnel D1 decennale crea 111 zone: 38 scadono senza retest, 50 vengono
invalidate e 23 arrivano al segnale. Il simulatore apre tutti i 23 eventi,
quindi l'opportunity loss e' 0%; il problema non e' un blocco di esecuzione.
Sul TRAIN il core conta 10 trade, PF 0,33 e -0,647R. Le altre cinque forme
restano tutte negative (PF da 0 a 0,52) e nessuna raggiunge il minimo di 30
trade. I SELL sono negativi in ogni variante; alcuni BUY sono appena positivi
ma su soli 3-8 trade, osservazione post-hoc insufficiente per una selezione.

VALIDATION e TEST restano sigillati. Il gate H1 fisso non e' ricostruibile per
tutto lo storico D1 e `NXS_SMCReactionOK` dipende dallo stato globale delle
zone dell'EA; entrambi ridurrebbero ulteriormente il campione. La strategia e'
stata disattivata e il rischio 5% non viene testato.

## OB_MIT

L'ordine reale degli include ha smentito la precedente descrizione di OB_MIT
come semplice alias sempre identico a ORDER_BLOCK. Il macro del performance
pack sostituisce il wrapper legacy: con `InpNXR_Enable=true` usa zone di
contesto M15/H1, lifecycle e trigger di rejection chiuso M15. Con il default
`false` avrebbe dovuto usare il core base, ma mancava il fallback e la
strategia risultava muta. Inoltre il selector 20 finiva dentro il selector 15,
ORDER_BLOCK poteva consumare prima la zona one-shot e SL/TP venivano calcolati
prima del rename, rendendo morto il profilo OB_MIT.

Il percorso base e' stato riparato: fallback esplicito, core senza selector,
strategia disabilitata incapace di consumare la zona, rename prima di
`NXS_DefaultSLTP` e profilo reale SL 1,5 / TP 4. Anche il Pine D1 usa ora la
barra precedente per rejection/invalidation, il profilo OB_MIT e il trailing
2,5 attivato dopo 0,5 ATR.

Con le stesse sei forme OB gia' congelate, il core base produce 23 segnali sul
dataset completo e ne apre 21: solo due sono bloccati da una posizione nella
stessa direzione. Sul TRAIN il profilo corretto fa 10 trade, PF 0,31 e
-0,631R. Tutte le varianti restano negative; full-range e' la meno debole con
14 trade e PF 0,66. Quindi lo sblocco aumenta la correttezza, non crea edge.

VALIDATION, TEST e rischio 5% restano chiusi. La modalita' NXR non viene
dedotta da questi numeri: serve uno storico M15 lungo allineato a H1, oggi
assente. Fino ad allora OB_MIT resta disattivata in entrambe le modalita'.

## FVG_CONT

L'audit ha prima corretto il contratto: il vecchio `sig_fvg_cont_ext`
aggregava H4 x4 (circa H16) ma veniva presentato come struttura H1. Nel live,
H1 e' invece fisso ed e' un timeframe inferiore all'ingresso H4. Il core
research ora include gap causale current contro due barre prima e la parte
OHLC obbligatoria di `NXS_SMCReactionOK`; il veto globale di `g_reaction`
resta esplicitamente non riprodotto. Il Pine e' stato corretto allo stesso
timing e il trailing live ora usa l'ATR del TF di profilo, non l'ATR M15.

Le varianti sono state congelate usando implementazioni pubbliche open source:
[filtro dimensione gap in ATR](https://www.tradingview.com/script/ZeBEYqrH-Fair-Value-Gap-Marker/),
[displacement della candela centrale](https://www.tradingview.com/script/9XR0LViS-CT-Displacement-FVG-Toolkit/),
[filtro di volatilita'](https://www.tradingview.com/script/UVYMaH7Y-Fair-Value-Gaps-FVG-UAlgo/)
e [contesto MTF/displacement](https://www.tradingview.com/script/E9scvKeU-Fair-Value-Gap-Zones-MTF-Wait-Close/).
Sono stati confrontati core reaction, vecchia EMA50, struttura H4, struttura
D1 realmente HTF, gap minimo 0,10 ATR e displacement centrale 0,50 ATR. Le
fonti definiscono soltanto regole candidate; non provano profitti sul Gold.

Il funnel completo trova 506 gap grezzi: la reazione direzionale ne blocca
118, il profilo EMA200 ne blocca 158 e il vecchio filtro sintetico x4 divide
esattamente il campione 253/253. L'execution audit del core parziale apre 138
dei 277 eventi freschi; 139 arrivano mentre una posizione e' gia' aperta
(89 stessa direzione, 50 opposta). Questi blocchi riducono le aperture del
50,2%, ma il TEST dimostra che rimuoverli non basta a creare edge robusto.

La struttura D1 vince il TRAIN: 51 trade, PF 1,61, +0,526R; la gestione
statica senza EMA200 e' praticamente identica e viene selezionata. VALIDATION
passa con 25 trade, PF 1,27 e +0,255R. Il TEST sigillato fallisce con 21 trade,
PF 0,67 e -0,297R; stress costi PF 0,63. Il vero H1 production mostra PF 1,75
su 22 trade recenti, ma il frammento marzo-agosto 2026 e' gia' holdout e non
puo' riaprire la selezione. Strategia live disattivata, fattibilita' broker e
rischio 5% non aperti.

## FVG_MIT

Il primo risultato dell'audit e' una correzione di timing. Nel base MQL5 il
gap e' ricostruito a eta fissa con shift 7/5, il rigetto viene dalla D1 chiusa
shift1 e il BID deve trovarsi nella zona durante la D1 successiva. Il vecchio
Python usava invece high/low della stessa D1 del rigetto come se fossero il
BID futuro. Ora il segnale chiuso e il gate sul prezzo di fill sono separati:
il backtest D1 riproduce senza look-ahead soltanto lo snapshot al next open.
Il Pine piazza uno stop-limit confinato alla zona per la sola D1 seguente, variante
intrabar dichiarata ma non equivalente ai tick MT5.

Le forme challenger sono state congelate da regole pubbliche: scelta tra
[touch, CE e full fill](https://www.tradingview.com/script/VsLxc2Iz/),
[first touch o rejection close con filtro ATR](https://www.tradingview.com/script/OW5M4xhU-FVG-Prime-Fair-Value-Gap-Prime/),
[mitigazione stateful su piu barre](https://www.tradingview.com/script/3q4Hafiv-Fair-Value-Gap-Absorption-Indicator-LuxAlgo/),
[stati fresh/testing/tested/rejected/filled e profondita](https://www.tradingview.com/script/aSaCCQZT-Fair-Value-Gap-Signals-UAlgo/)
e [partial/full mitigation](https://www.tradingview.com/script/6oYXzwzQ-FvgCalculations/).
Sono state confrontate forma production open-only, vecchio proxy, first-touch
con body, rejection-close, CE+rejection e displacement+pin. Le fonti
definiscono regole, non dimostrano edge sul Gold.

Il funnel completo trova 940 zone base a eta fissa. Solo 230 hanno il rigetto
richiesto; 43 aprono gia dentro la zona il giorno dopo e 45 ulteriori setup la
toccano soltanto intraday, quindi restano non simulabili con precisione D1.
Il base corretto e' negativo sul TRAIN: 18 trade, PF 0,82 e -0,154R. La forma
stateful CE passa il TRAIN (35 trade, PF 2,26, +1,131R) e seleziona target 3
ATR, ma fallisce la VALIDATION: 12 trade, PF 0,75 e -0,249R. Il TEST resta
sigillato.

Il percorso NXR non viene dedotto da questi risultati: usa zone M15/H1,
reaction M15, lifecycle dei tocchi e target di liquidita strutturali. Senza
storico M15 pluriennale allineato a H1 non e' validabile. FVG_MIT viene quindi
disattivata, e fattibilita broker e rischio 5% restano chiusi.

## IFVG

L'audit di contratto ha corretto il Pine, che usava `close[1]` insieme alle
barre `[2]/[4]` ed era quindi una H4 in ritardo rispetto al MQL. La mappa
causale corretta al close Pine è current/[1]/[3] per gli shift MQL 1/2/4;
l'ingresso del backtest avviene al next open. Il percorso NXR resta distinto:
zone persistenti M15/H1, inversione dopo close-through e successiva reaction
M5.

Le forme challenger sono state congelate usando lifecycle pubblici e open
source: [FVG che persiste e cambia polarità dopo la rottura](https://www.tradingview.com/script/eReDWB2w-edgeful-iFVG-inverse-fair-value-gaps/),
[solo FVG intatti prima del flip](https://www.tradingview.com/script/rnVyPTMO/),
[invalidazione confermata dalla chiusura, non dalla wick](https://www.tradingview.com/script/q3MgTIF7-FVG-Invalidation-Alerts/),
[retest con conferma close o wick](https://www.tradingview.com/script/JT17jO6n-Time-Based-Fair-Value-Gaps-FVG-with-Inversions-iFVG/)
e [IFVG immediato dopo una sequenza strutturale](https://www.tradingview.com/script/PYg9cFMp-Inversion-Fair-Value-Gap-Model-PJ-Trades/).
Sono stati confrontati base production, due ablation del CHoCH/reaction,
invalidazione stateful con/senza filtro ATR, fresh-only e due first-retest.
Le fonti definiscono regole candidate, non provano profitti su XAUUSD.

Il funnel completo trova 319 gap base e 16 invalidazioni complete; tutte e 16
passano anche la reaction candle, ma il CHoCH sulla stessa barra ne blocca 15.
Il base esegue quindi un solo trade nel TRAIN. Le varianti stateful generano
36-337 barre-segnale sul dataset completo. Nel TRAIN, però, quelle con almeno
30 trade restano fra PF 0,84 e 0,99; le sole forme positive hanno 3-9 trade e
non sono selezionabili. Non esiste quindi un vincitore TRAIN: VALIDATION e
TEST restano sigillati.

IFVG viene disattivata. NXR non viene giudicato dai risultati H4 e resta da
testare solo quando esisterà uno storico pluriennale M15+H1+M5 allineato.
Fattibilità broker, rischio 5% e interesse composto restano chiusi.
