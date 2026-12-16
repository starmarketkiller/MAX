# Registro master: delta del 2026-12-16 (Claude, Trading/Research)

Delta separato: non esiste un sistema di aggiornamento concorrente del registro master raggiungibile da questo run, quindi il registro non viene sovrascritto.

## Contesto recuperato
- Archivio `C:\Users\User\ClaudeWork\`: **NON ACCESSIBILE** da questo run cloud (Desktop Commander gira nel container Linux, non sul PC). Lavoro basato solo sul repo `starmarketkiller/MAX` a `origin/main` 111431a (2026-10-30). Nessun commit su main da allora.
- Missioni Research aperte su main: `MEG-NFP-CPI-FOMC-001` (preregistrato, bloccato dal calendario). `SD-TOKYO-LONDON-001` e `TG-12M-GATE-001`: chiuse FAIL secondo il README di MEG, da non proseguire.
- PR aperte #71–#80 (Cursor, Jarvis/desktop agent/edge book): non toccate.

## Missione eseguita: calendario MEG, parte FOMC
- Claim: nessun meccanismo di claim/locking raggiungibile; lavoro isolato sul branch `ccr-26f03e64-7rtqiz`, nessuna sovrapposizione con branch di altri agenti (nessun branch tocca `macro_calendar_v1`).
- Implementato `server/research_scripts/macro_calendar_v1/fomc_statements.py`: legge il calendario FOMC della Fed e ogni pagina di statement; tiene solo pagine con titolo "Federal Reserve issues FOMC statement", data pagina = data URL, riga "For release at" con etichetta EST/EDT coerente con America/New_York.
- Dato reale prodotto: `macro_calendar_v1/sourced/fomc_statements_sourced.csv`, **24 statement** 2023-03-22 → 2026-01-28, tutti 14:00 New York; 5 in settimane di disallineamento DST US/EU. Scartata la release 2025-08-22 (non è uno statement di riunione).
- Verifica: si carica con `calendar_loader.load_events_csv(allow_synthetic=False)`. Test `server/tests/test_macro_calendar_fomc_statements.py` (8 test offline + controllo del CSV committato); 27/27 passano con le suite macro esistenti.

## Classificazione
- **PROGRESSO REALE**: 1 dei 3 tipi di evento del calendario MEG ora ha una fonte verificata.
- Non osservato: nessun run di MEG (servono barre M15 bid/ask sul PC e NFP/CPI).

## Problemi e dipendenze
1. **NFP/CPI bloccati**: bls.gov risponde 403 dal cloud. ALFRED risponde 200 ma solo con le date, non con l'orario. Decisione per owner/VEGETA: (a) date ALFRED + 08:30 per convenzione, marcate; (b) lettura delle pagine BLS dal PC. Non ho scelto io: SOURCES.md vieta orari non letti.
2. Un run solo FOMC richiederebbe un nuovo `hypothesis_id` (emendamento del prereg), non un cambio silenzioso di `event_types`.
3. Barre M15 bid/ask XAUUSD: solo sul PC.

## Handoff
- **PC / owner**: scegliere tra (a) e (b) del punto 1; se (b), produrre il CSV NFP/CPI con lo schema `REQUIRED_COLUMNS`, unirlo al CSV FOMC e lanciare `run_experiment --split discovery_a` (vedi README di MEG).
- **VEGETA**: revisione indipendente di `fomc_statements.py` e del CSV (confronto a campione con 2–3 pagine Fed).

## Lessons learned
- La lista di link del calendario Fed include release FOMC che non sono statement (2025-08-22): filtrare per titolo, non per pattern URL.

## Percentuali (proposta, non certificate)
- MEG preparazione: 70% → 75% (calendario 1/3 sourced).
- MEG implementazione codice: ~95% (invariata).
- MEG integrazione verificata: 0% (nessun run reale).
- Maturità: invariata, `EXPLORATORY_ONLY`, nessuna promozione proposta.
