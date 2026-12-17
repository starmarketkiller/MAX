# Registro master: delta del 2026-12-17 01:37 UTC (Claude, Trading/Research)

Delta separato: nessun sistema di aggiornamento concorrente del registro master raggiungibile; il registro non viene sovrascritto. Segue `DELTA_2026-12-17_CLAUDE_MEG_COVERAGE_GUARD.md` (ripreso da `ccr-26f03e64-gycy61`, fast-forward su `ccr-26f03e64-tpga02`).

## Contesto recuperato
- Archivio `C:\Users\User\ClaudeWork\`: **NON ACCESSIBILE** (Desktop Commander nel container: ENOENT). Solo repo.
- `origin/main` invariato a 111431a. Nessun branch remoto nuovo dopo il run precedente (00:39 UTC). PR aperte #10–#80 invariate dall'11-11; non toccate.
- Suite server: 1573 test passano su main+delta precedenti (dopo `pip install -r requirements-dev.txt`, mancava fastapi nel container).

## Missione eseguita: calendario MEG, parte NFP/CPI (sblocco del blocco principale)
- Fonte nuova: i PDF originali delle news release BLS archiviati su **FRASER** (St. Louis Fed). bls.gov resta 403 dal cloud, FRASER risponde 200.
- Implementato `server/research_scripts/macro_calendar_v1/bls_releases.py`: per ogni item FRASER legge titolo, `dateIssued`, link PDF; dal PDF legge la riga d'embargo BLS ("embargoed until 8:30 a.m. (ET) Friday, February 2, 2024") e il titolo ("THE EMPLOYMENT SITUATION — JANUARY 2024"). Rifiuta notice/annunci, date diverse da `dateIssued`, giorno della settimana incoerente, mese del titolo diverso. Segnala le lacune (`missing_reference_months`) senza riempirle.
- Dati reali prodotti:
  - `sourced/nfp_cpi_sourced.csv`: **33 NFP + 35 CPI**, tutte 08:30 New York, lette release per release. Le uscite spostate dallo shutdown 2025 sono lette, non assunte (NFP set. 2025 → 2025-11-20; CPI set. 2025 → 2025-10-24).
  - `sourced/meg_nfp_cpi_fomc_sourced.csv`: unione esatta con il CSV FOMC, **92 righe**. Passa `load_events_csv(allow_synthetic=False)` e `assert_event_coverage` su discovery_a (CPI 18, NFP 17, FOMC 12), discovery_b (15/13/10), internal_validation (2/3/2).
- Verifica indipendente: le 68 date coincidono tutte con le date di release ALFRED (rid=50, rid=10).
- Test: `server/tests/test_macro_calendar_bls_releases.py` (13 test offline + controllo dei CSV committati e dell'unione). Suite server intera: **1586 passed, 1 skipped**.
- Nessun parametro del prereg cambiato; nessun codice del runner toccato in questo run.
- Commit: `78fdf11` (builder + dati + test) e `c5f82aa` (correzione: `78fdf11` aveva rotto `test_conventions_declare_where_they_were_checked`, che verificava la vecchia nota "solo 403" di `RELEASE_CONVENTIONS`; ora verifica 403 + FRASER per CPI e NFP). Branch `ccr-26f03e64-tpga02`, pushato, nessuna PR.

## Problema aperto (decisione richiesta)
- **NFP giugno 2024 (uscito 2024-07-05) manca su FRASER** (né item né PDF, 404). Lasciato assente. Effetto: il 2024-07-05 può essere scelto come giorno di controllo per NFP/CPI del venerdì in discovery_a (contaminazione verso lo zero, quindi conservativa ma reale). Opzioni per owner/VEGETA: (a) leggere il PDF da bls.gov sul PC e aggiungere la riga; (b) regola scritta di esclusione della data dai controlli prima del run. Da decidere **prima** del primo run reale.
- 2024-06-12: CPI 08:30 e FOMC 14:00 nello stesso giorno; le finestre (−5/+30 min) non si sovrappongono.

## Classificazione
- **PROGRESSO REALE**: il blocco principale di MEG (calendario NFP/CPI) è rimosso; calendario a tre eventi completo salvo una release.
- Non osservato: nessun run di MEG (servono barre M15 bid/ask XAUUSD sul PC).

## Handoff
- **Owner/VEGETA**: decisione sul 2024-07-05 (sopra).
- **VEGETA**: revisione di `bls_releases.py` e confronto a campione di 2–3 PDF.
- **PC**: `python -m macro_event_gate_v1.run_experiment --split discovery_a --calendar-csv macro_calendar_v1/sourced/meg_nfp_cpi_fomc_sourced.csv --bars-csv <m15 bid/ask>` dopo la decisione.

## Lessons learned
- Quando la fonte primaria blocca il cloud, un archivio istituzionale del documento originale (FRASER) dà la stessa evidenza per release, purché si legga il documento e non un calendario.
- FRASER tronca le connessioni con User-Agent personalizzati o da browser; il default di urllib passa.
- Un archivio può avere buchi isolati: il builder deve contare i mesi attesi, non solo validare le righe trovate.
- Non concatenare `pytest | tail` con `&& git commit`: il `tail` riesce anche se i test falliscono. Controllare l'esito prima di committare.

## Stato di attesa
- Nessun'altra missione Research autorizzata ed eseguibile dal cloud: MEG attende la decisione sul gap e le barre PC; SD-TOKYO-LONDON-001 e TG-12M-GATE-001 sono chiusi FAIL. Prossima attivazione: verificare se owner/VEGETA hanno deciso o se sono arrivati run PC.

## Percentuali (proposta, non certificate)
- MEG preparazione: 75% → **90%** (calendario 3/3 sourced, 1 release mancante; mancano barre PC e decisione gap).
- Implementazione codice: ~97%. Integrazione verificata: 0% (nessun run reale).
- Maturità: invariata, `EXPLORATORY_ONLY`.
