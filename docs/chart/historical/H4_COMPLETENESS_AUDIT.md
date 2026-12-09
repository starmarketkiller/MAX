# Audit di completezza H4 — 2.393 barre, 509 non complete (CUMULATIVE-RELEASE-01 / Fase 03)

Sola lettura (`tools/h4_completeness_audit.py`, evidenza `h4_completeness_audit.json` + `calendar_rule_overreach.json`). **Nessuna regola di completezza, nessuna barra e nessun segmento dello store è stato modificato**; le etichette qui sotto sono euristiche indipendenti dal calendario dello store e non cambiano alcun codice.

## 1. Riconciliazione (identità esatte)
| Voce | Valore |
|---|---|
| Barre H4 | 2.393 = 1.884 COMPLETE (78,73 %) + 456 PARTIAL (19,06 %) + 53 GAP (2,21 %) |
| Non complete | 509/2.393 = 21,27 % |
| Σ minuti presenti nelle barre H4 | 530.331 = record M1 (uguaglianza esatta) |
| Minuti di bordo (fuori copertura) | 360 (2 barre: apertura 2023-02-05 20:00 e chiusura 2024-08-02 20:00) |
| Identità per barra: presenti + mancanti + bordo | 530.331 + 43.629 + 360 = 574.320 = 2.393 × 240 ✔ |
Copertura: primo M1 2023-02-05 23:00 UTC, fine 2024-08-02 21:00 UTC.

## 2. Classificazione delle 509 barre non complete (per tipo di minuti mancanti contenuti)
| Categoria | Barre | Note |
|---|---|---|
| Solo pausa giornaliera (≈ 21:00–22:00 UTC, 60 min) | 219 | la barra 20:00–24:00 contiene sempre la pausa |
| Solo chiusura di fine settimana | 135 | |
| Pausa giornaliera + minuti isolati senza tick | 78 | |
| Solo minuti isolati senza tick (1–8 min) | 32 | concentrati verso le 23:xx UTC (liquidità minima), ma non solo; 51 delle 53 GAP |
| Festività / chiusure anticipate (Presidents, Memorial, Juneteenth, 4 luglio, Labor, Thanksgiving, Natale, Capodanno, MLK) | 18 (+10 con minuti isolati) | |
| Fine settimana + minuti isolati | 8 | |
| Venerdì Santo (2023-04-07, 2024-03-29; chiusura da giovedì 20:59 a domenica) | 3 + 1 | l'euristica li etichetta "lunga non classificata": sono due weekend lunghi |
| Buchi infragiornalieri 10–99 min | 3 (1 + 1 + 1 con altri minuti) | 2023-09-14 13:50 (10 min, **non spiegato da nessuna regola**), 2023-09-25 10:06 (54 min), 2024-02-18 23:14 (11 min) |
| Solo bordo di copertura | 2 | prima e ultima barra |
Minuti mancanti nelle barre non complete per etichetta: pausa giornaliera 17.821, weekend 21.540, festività 3.294, Venerdì Santo 602, isolati 297, infragiornalieri 75.

Le 53 GAP: **51** contengono solo minuti isolati senza tick (1–8 min; 53 occorrenze da 1 minuto, 4 da 2, 3 da 5, 2 da 3, 1 da 8); 1 contiene il buco di 10 min del 2023-09-14 (+5 min isolati); 1 è la chiusura anticipata del Ringraziamento 2023-11-23 (la regola candidata copre 90 minuti su 91).

## 3. Effetto del criterio di completezza (nessuna modifica)
Una barra è COMPLETE solo se **ogni** minuto atteso ha almeno un tick; con calendario NON verificato nessun minuto è "atteso-chiuso", quindi qualunque barra che contenga una pausa è PARTIAL. È un criterio conservativo e dichiarato.
Sensibilità **ipotetica, non applicata**: se pausa giornaliera, weekend e festività note fossero attese (richiede un calendario verificato), 372 delle 509 diventerebbero COMPLETE (1.884 + 372 = 2.256/2.393 = 94,27 %), mentre 137 resterebbero non complete (minuti isolati, buchi, bordo). Questo numero **non** va usato come percentuale di qualità finché il calendario non è verificato.

## 4. Difetto trovato: regole del calendario candidato troppo generali (non corretto, decisione all'owner)
Il calendario candidato è inferito da chiusure ricorrenti (≥ 2). Le regole 5 (`giovedì 20:59, 4.381 min`, da Venerdì Santo) e 8 (`venerdì 21:59, 4.381 min`, da Natale/Capodanno) si applicano a **tutti** i giovedì/venerdì e coprono ~73 ore: minuti realmente mancanti il venerdì o il lunedì (fino alle 23:00) risultano "spiegati".
- 38 run di minuti mancanti (34 isolati, 2 Venerdì Santo reali, 54 min del lunedì 2023-09-25, 11 min della domenica 2024-02-18) sono spiegati **solo** da queste regole;
- **33 barre H4 PARTIAL sarebbero GAP** con regole esatte (GAP 53 → ~86): il numero di GAP è quindi una **sottostima**;
- **effetto sul numero di COMPLETE: zero** (PARTIAL e GAP sono entrambi non complete). Nessuna percentuale migliora né peggiora.
Correzione proposta (richiede approvazione, non applicata): non inferire regole da chiusure che si ripetono meno di una volta per ciclo di calendario oppure limitare le regole lunghe alle sole date osservate; ricostruzione dello store con nuovo hash.

## 5. Limiti
Calendario del feed non verificato; elenco festività statico (euristica); minuti "isolati" = nessun tick in quel minuto (liquidità o interruzione del feed non distinguibili con i soli dati); barre dal solo bid.
