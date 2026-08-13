---
type: note
domain: trading
status: paused
tags: [trading, nexus-ea, strategia, ifvg, xauusd]
strategia: IFVG
created: 2026-07-12
updated: 2026-08-06
---

# Strategia: IFVG

## Stato corrente

Disabilitata in produzione. Il percorso base H4 non ha un campione sufficiente;
le varianti stateful abbastanza frequenti non mostrano edge nel TRAIN. Il
percorso NXR M15/H1+M5 è separato e non è stato validato.

## Contratto base verificato

- Timeframe: H4.
- FVG bullish: `low shift2 > high shift4 + 0,2 ATR`; bearish speculare.
- Invalidazione: la chiusura shift1 attraversa completamente il bordo opposto.
- Reazione: corpo direzionale shift1 maggiore di 0,3 ATR.
- Conferma: CHoCH del motore strutturale sulla stessa barra shift1.
- Entry: primo prezzo disponibile dopo la chiusura; nel research, next H4 open.
- SL: bordo del gap ±0,5 ATR; TP: 2,4 ATR dall'entry.
- Profilo: EMA200 H4; overlay globale trail 2,5 ATR dopo +1 ATR.

Mappa causale Python/Pine: shift1 = current, shift2 = `[1]`, shift4 = `[3]`.
Il vecchio Pine usava `close[1]` e `[2]/[4]`, quindi era una barra H4 in
ritardo. È stato corretto.

## Funnel dei blocchi

Dataset congelato XAUUSD H4: 2500 barre, 5 novembre 2024 - 5 agosto 2026.

- 319 gap base con ampiezza minima 0,2 ATR.
- 16 invalidazioni complete.
- Tutte e 16 passano anche la reaction candle.
- Il CHoCH obbligatorio sulla stessa barra ne blocca 15.
- Resta 1 segnale base; l'EMA200 non lo blocca.

Quindi il collo di bottiglia base è il CHoCH simultaneo, non il router né il
filtro EMA. Rimuoverlo non risolve però la qualità: le ablation positive hanno
solo 3 trade nel TRAIN.

## Varianti web congelate

Sono state confrontate otto forme causali: production, reaction senza CHoCH,
close-only, invalidazione stateful con filtro 0,2 ATR, stateful senza filtro,
fresh-only, first-retest con close reclaim e first-retest al wick touch.

Le regole derivano da implementazioni pubbliche che trattano il lifecycle
FVG -> rottura -> cambio di polarità, la freschezza prima del flip e il retest
con conferma close/wick. Sono fonti di regole, non prove di profitto su Gold.

## Risultati staged

Nel TRAIN (prime 1500 H4, costi retail, rischio analitico 1%):

- Base production: 1 trade, +1,28R; campione inutilizzabile.
- Reaction senza CHoCH: 3 trade, PF 2,79; campione inutilizzabile.
- Fresh-only stateful: 9 trade, PF 1,08; campione inutilizzabile.
- Stateful 0,2 ATR immediata: 48 trade, PF 0,88, -0,069R.
- Stateful senza filtro ATR: 59 trade, PF 0,99, +0,002R ma rendimento netto
  negativo dopo costi.
- First-retest close: 27 trade, PF 0,56.
- First-retest wick: 45 trade, PF 0,84.

Nessuna variante soddisfa insieme campione minimo, PF >1 ed expectancy
positiva. Non è stato selezionato alcun vincitore; gestione, VALIDATION e TEST
restano chiusi. Di conseguenza non si aprono fattibilità broker, leva, rischio
5% o interesse composto.

## Percorso NXR

NXR non è la forma stateful H4 testata sopra. Usa zone FVG persistenti M15/H1,
crea l'IFVG dopo una close-through, attende una successiva reaction M5 e usa
stop/target strutturali. Serve uno storico pluriennale M15+H1+M5 allineato;
il repository possiede soltanto un giorno di tick M5 locale, quindi oggi non
è una prova eseguibile onestamente.

## Prossimo requisito per riaprire

Acquisire dati intraday Gold allineati e congelati per almeno tre anni,
replicare il lifecycle NXR e ripetere TRAIN -> VALIDATION -> TEST sigillato.
Non riattivare IFVG sulla base del singolo trade positivo H4.

## Collegamenti

[[MOC - Trading]] · [[MOC - Strategie]] · [[NEXUS EA - Struttura Interna vs Esterna — Framework]]
