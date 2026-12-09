# Malaysian SNR — contratto fonte e diagnosi (13/08/2026)

## Verdetto operativo

`MALAYSIAN_SNR` non deve essere giudicata dai risultati attuali del sito o
dell'EA: i due motori non implementano il setup descritto nei manuali e non
sono neppure in parita' tra loro. Il percorso live legacy viene disabilitato
finche' il contratto multi-timeframe qui sotto non supera un audit su storico
M15/H1 abbastanza lungo.

Il proxy H4 delle regole fonte e' un controllo negativo utile, non un test
conclusivo della strategia completa. Sul TRAIN 05/11/2024-19/11/2025:

- proxy sito (estremi di 20 chiusure): 105 trade, PF 0,99, expectancy +0,003R;
- A/V close-open, primo retest di wick: 89 trade, PF 0,78, expectancy -0,160R;
- origine GAP di una candela impulso >=1 ATR, primo retest: 16 trade, PF 0,38,
  expectancy -0,561R;
- origine GAP + engulfing sul retest: 6 trade, PF 0,79, campione insufficiente.

Nessuna variante fonte ha superato il TRAIN. VALIDATION e TEST sono rimasti
sigillati; rischio 5% e gara tra strategie non sono autorizzati.

## Cosa indica l'esempio GOLD M15 del 13/08

La linea intorno a 4388,45 coincide qualitativamente con il concetto di
GAP-SNR originato da impulso/flipzone: il prezzo torna sulla linea e reagisce.
Nello stesso esempio, pero', il sell-off avviene dopo il fallimento del rialzo
e la rottura della microstruttura ascendente. L'immagine supporta quindi questa
sequenza, non la regola piu' semplice "tocca la linea, entra":

`POI HTF close-open -> sweep/rejection LTF -> break of structure -> pullback/QML -> entry`

La reazione mostrata e' un caso coerente con il metodo, non una stima della sua
frequenza o redditivita'.

## Contratto meccanico da implementare

### 1. Storyline e POI HTF

1. Weekly/Daily definiscono bias e livelli di liquidita', senza EMA200
   generica sullo stesso timeframe dell'entry.
2. Daily/H4 individuano una zona close->open tra due candele adiacenti.
3. La famiglia `GAP_SNR` nasce all'origine di una candela momentum; A/V classica
   e GAP momentum restano varianti distinte.
4. La zona e' `fresh` finche' non viene toccata. Un body touch la rende
   non-fresh; un full-body break la gira da supporto a resistenza o viceversa.
5. Primo retest e retest 1-3 restano due challenger separati, perche' i manuali
   non sono perfettamente concordi.

### 2. Conferma H1/M15

1. Il prezzo deve prima interagire con una POI HTF gia' chiusa e disponibile.
2. Il touch valido deve mostrare almeno una tra sweep-reclaim, rejection di
   wick o engulfing; il body touch semplice non basta.
3. Dopo il rifiuto si attende un vero break della struttura LTF precedente al
   touch. La stessa candela non puo' creare POI, confermarla ed entrare.
4. L'entry avviene sul pullback successivo nella zona close-open/QML generata
   dal displacement del break, preferibilmente in Londra o New York.
5. Se compaiono POI opposte contemporaneamente il setup e' ambiguo e non entra.

### 3. Gestione e causalita'

1. Fill all'open della barra successiva al segnale chiuso.
2. SL oltre l'estremo dello sweep/reaction e oltre la POI con buffer di spread,
   non un moltiplicatore ATR sganciato dalla geometria.
3. Target prima sulla liquidita' opposta; profili 2R/3R/5R possono competere
   soltanto sul TRAIN.
4. In una barra che colpisce sia SL sia TP si assume SL prima (adverse-first).
5. Costi retail e stress, BUY/SELL separati, sessione e regime sono obbligatori.

## Perche' oggi apre pochi trade

| Blocco | Effetto verificato |
|---|---|
| Massimo/minimo di 12 chiusure H4 | sostituisce la primitiva close->open e perde molte linee d'impulso reali |
| Rigetto D1 | comprime un setup che nasce HTF ma si esegue su H1/M15 |
| Fascia di touch +/-0,4 ATR H4 | scarta sweep profondi che i manuali considerano informativi |
| EMA200 sul TF strategia | aggiunge un gate non appartenente alla storyline fonte |
| Score nudo 68-77 contro floor 80 | quasi tutti i segnali richiedono bonus esterni per essere eseguibili |
| NXR disabilitato | il solo percorso con zone close-open e reazioni M15 non e' attivo |
| NXR limitato a M15/H1 | anche se attivato, non costruisce ancora la storyline Weekly/Daily/H4 richiesta |
| Proxy sito a 20 estremi | produce 748 segnali H4 grezzi, ma misura una terza strategia diversa |

Il motore sito ha censito 748 segnali grezzi sul dataset H4 completo; 434
(58,0%) sarebbero bloccati dal solo EMA200. Non e' la spiegazione dei 10 trade
in cinque anni del legacy live: quella rarita' deriva soprattutto dalla catena
D1 + fascia H4 + score minimo + competizione esterna.

## Dati disponibili e decisione

- H4: 2.500 barre, 05/11/2024-05/08/2026, circa 638 giorni;
- H1: 2.500 barre, circa cinque mesi;
- M15 lungo: assente;
- broker ticks/spread dinamico/slippage: assenti dal proxy Yahoo.

Il prossimo test decisionale richiede almeno tre anni di M15 XAUUSD omogenei,
da cui ricostruire H1/H4/D1/W1 nella stessa pipeline. Fino ad allora si puo'
verificare la causalita' del codice e fare smoke test recenti, ma non promuovere
il rischio reale.

## Riproducibilita'

- audit: `server/research_scripts/malaysian_snr_potential_audit.py`;
- risultato congelato: `server/data_cache/malaysian_snr_potential_audit_v1.json`;
- test contratto: `server/tests/test_malaysian_snr_potential_audit.py`;
- fonti: i quattro PDF in `docs/sources/corpus/` citati dall'audit JSON.
