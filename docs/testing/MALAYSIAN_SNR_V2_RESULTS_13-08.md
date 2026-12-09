# Malaysian SNR V2 — implementazione e test (13/08/2026)

## Esito

La V2 corregge il contratto e la frequenza, ma **non supera il test finale**.
Resta research-only e la strategia live legacy rimane disabilitata.

La macchina a stati separa:

- Classic A/V close-open;
- GAP originato da candela impulso;
- flip RBS/SBR dopo full-body break;
- entrata diretta su wick rejection;
- entrata confermata: rejection -> structure break -> pullback.

Non sono stati aggiunti EMA, oscillatori o sessioni come hard gate. Le linee
close-open definiscono la zona; l'ATR serve soltanto come piccolo buffer di
esecuzione e per lo stop strutturale.

## Codice

- motore: `server/research_scripts/malaysian_snr_v2.py`;
- matrice base: `server/research_scripts/malaysian_snr_v2_backtest.py`;
- tuning train-only: `server/research_scripts/malaysian_snr_v2_tuning.py`;
- walk-forward: `server/research_scripts/malaysian_snr_v2_walkforward.py`;
- test: `server/tests/test_malaysian_snr_v2.py`.

Il motore usa solo barre chiuse. Una zona viene resa disponibile dopo la
chiusura del timeframe setup; la barra di creazione non puo' creare, toccare e
confermare la propria zona. Il fill avviene all'open della barra successiva.

## QA causale

Quindici test Malaysian complessivi superati:

- 7 test V2;
- 8 test dell'audit precedente, senza regressioni.

I test V2 coprono disponibilita' causale MTF, touch di corpo invalido seguito
da wick valida, flip, sequenza rejection/break/pullback e stop oltre l'estremo
della reazione.

## Matrice iniziale, campione completo descrittivo

Costi `retail_standard`, rischio 1%, target 2R.

| Scope | Variante | Trade | PF | Exp. R | DD % |
|---|---|---:|---:|---:|---:|
| H4 stesso TF | legacy | 169 | 1,01 | +0,019 | 22,60 |
| H4 stesso TF | Classic direct | 156 | 1,11 | +0,083 | 16,62 |
| H4 stesso TF | GAP confirmed | 11 | 3,98 | +0,875 | 2,08 |
| H4 -> H1 | legacy | 163 | 0,79 | -0,140 | 24,58 |
| H4 -> H1 | GAP direct | 15 | 1,30 | +0,212 | 4,22 |
| H4 -> H1 | Classic confirmed | 15 | 2,11 | +0,440 | 3,22 |
| H4 -> H1 | GAP confirmed | 7 | 2,94 | +0,606 | 2,14 |

I risultati positivi con 7-15 trade non sono sufficienti per promuovere la
strategia. Nel train la soglia campione non e' stata superata dalle varianti
con edge piu' alto.

## Tuning train-only

Sono state provate 126 configurazioni sorgente-consistenti, variando soltanto:

- precisione della linea close-open;
- qualita' della wick;
- forza/body ratio dell'impulso;
- lookback della microstruttura;
- tolleranza del pullback.

Tredici configurazioni hanno superato il gate train. La prima era Classic
confirmed: 12 trade, PF 5,76, expectancy +0,947R. La finestra di validation ha
pero' prodotto un solo trade, perdente (-1,11R). Esito: `FAIL_VALIDATION`.

## Walk-forward finale

Poiche' la validation era ormai stata osservata, e' stata incorporata nello
sviluppo. L'ultimo 20% e' rimasto sigillato. La configurazione selezionata e':

- famiglia: GAP direct;
- setup H4, esecuzione H1;
- impulso >= 0,5 ATR;
- body/range >= 0,45;
- buffer linea 0,04 ATR;
- wick >= 10% del range;
- massimo tre touch.

| Blocco sviluppo | Trade | PF | Exp. R |
|---|---:|---:|---:|
| 1 | 8 | 1,71 | +0,396 |
| 2 | 6 | 1,60 | +0,360 |
| 3 | 7 | 1,41 | +0,236 |
| 4 | 9 | 1,23 | +0,168 |

Sul blocco finale: 5 trade, 0 vincitori, PF 0, expectancy -1,176R. Con costi
stress l'expectancy scende a -1,302R. Esito: `FAIL_FINAL_FOLD`.

Sul campione completo a rischio 5% la stessa configurazione produce 36 trade,
PF 0,98, ritorno -2,65% e drawdown 33,12%. Il 5% non e' autorizzato live.

## Diagnosi

La traduzione visuale precedente bloccava troppi trade; questo problema e'
stato corretto. Il nuovo problema misurato e' la stabilita' di regime: il GAP
direct degrada progressivamente nei quattro blocchi di sviluppo e collassa nel
quinto.

Il prossimo test decisionale richiede uno storico M15 lungo e omogeneo. Da M15
si devono ricostruire H1/H4 nella stessa pipeline e testare separatamente:

1. H4 -> M15 e H1 -> M15;
2. direct contro breakout-pullback;
3. QML/QMX, storyline e sessione come feature/ablation, non tutte come gate;
4. nuovo holdout non usato durante questa iterazione.

Artefatti completi:

- `server/data_cache/malaysian_snr_v2_backtest_v1.json`;
- `server/data_cache/malaysian_snr_v2_tuning_v1.json`;
- `server/data_cache/malaysian_snr_v2_walkforward_v1.json`.
