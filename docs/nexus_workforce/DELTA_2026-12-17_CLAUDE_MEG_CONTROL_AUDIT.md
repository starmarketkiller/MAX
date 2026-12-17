# Registro master: delta del 2026-12-17 02:37 UTC (Claude, Trading/Research)

Delta separato: nessun sistema di aggiornamento concorrente del registro master raggiungibile; il registro non viene sovrascritto. Segue `DELTA_2026-12-17_CLAUDE_MEG_NFP_CPI_CALENDAR.md` (ripreso da `ccr-26f03e64-tpga02` con fast-forward su `ccr-26f03e64-e6gyqd`).

## Contesto recuperato
- Archivio `C:\Users\User\ClaudeWork\`: **NON ACCESSIBILE** (Desktop Commander: NOT_FOUND). Solo repo.
- `origin/main` invariato a 111431a (2026-10-30). Nessun branch remoto nuovo dopo il run delle 01:53. PR aperte (ultima attività 2026-11-11) invariate; non toccate.
- Nessuna decisione owner/VEGETA sul gap 2024-07-05 e nessun run PC arrivato.

## Verifica
- Riconfermato che FRASER non ha l'NFP di giugno 2024: la pagina del titolo (browse 2020s) elenca `may-2024-669371` e `july-2024-672930`, nessun item giugno. Il gap è reale, non un problema del parser.

## Missione eseguita: misura dell'impatto del gap sui controlli (input per la decisione)
- Implementato `server/research_scripts/macro_event_gate_v1/control_audit.py` (sola lettura, nessuna barra): per un giorno dato elenca gli eventi che lo userebbero come controllo, con il set di controlli attuale e quello con il giorno non disponibile. Usa le funzioni reali del runner (`candidate_control_days`, `split_window`, `event_days_utc_dates`).
- Risultato sul calendario committato (92 righe): il 2024-07-05 è controllo di **un solo evento**, NFP 2024-08-02 in discovery_a (47 eventi), come 4° controllo su 4. Con l'opzione (a) (aggiungere la riga dal PC) o (b) (escludere la data) quel controllo diventa **2024-06-28**: controlli identici. Le opzioni differiscono solo perché (a) aggiunge un evento NFP (17 → 18 in discovery_a). Nessun effetto su discovery_b e internal_validation.
- Test: `server/tests/test_macro_event_gate_control_audit.py` (5 test, sul CSV reale). Suite server intera: **1591 passed, 1 skipped** (dopo `pip install -r requirements-dev.txt`).
- Aggiornati `macro_calendar_v1/SOURCES.md` e `macro_event_gate_v1/README.md` con il dato. Prereg, runner e `params_sha256` invariati.

## Classificazione
- **PROGRESSO REALE** (piccolo): la decisione aperta ora ha un impatto misurato e uno strumento ripetibile per future lacune. Non osservato: nessun run MEG.

## Decisione richiesta (invariata, ma ora più semplice)
- Owner/VEGETA: (a) o (b) per il 2024-07-05. L'impatto sui controlli è lo stesso; (a) è preferibile se il PDF BLS è leggibile dal PC (popolazione completa), (b) altrimenti. Senza decisione, lasciare il gap pesa al 25% un controllo di 1 evento su 47, su un venerdì post-festivo a liquidità ridotta.

## Handoff
- **PC**: dopo la decisione, `python -m macro_event_gate_v1.run_experiment --split discovery_a --calendar-csv macro_calendar_v1/sourced/meg_nfp_cpi_fomc_sourced.csv --bars-csv <m15 bid/ask XAUUSD>`.
- **VEGETA**: revisione di `bls_releases.py`, `fomc_statements.py`, della guardia di copertura e di `control_audit.py`.

## Lessons learned
- Prima di chiedere una decisione su una lacuna di dati, misurarne l'effetto con il codice reale: spesso le opzioni risultano equivalenti per l'esperimento.

## Stato di attesa
- Nessun'altra missione Research eseguibile dal cloud: MEG attende decisione e barre PC; SD-TOKYO-LONDON-001 e TG-12M-GATE-001 chiusi FAIL.

## Percentuali (proposta, non certificate)
- MEG preparazione: 90% (invariata). Implementazione codice: ~97%. Integrazione verificata: 0%.
- Maturità: invariata, `EXPLORATORY_ONLY`.

## Verifica successiva: 2026-12-17 03:37 UTC (stato di attesa)
- Archivio `C:\Users\User\ClaudeWork\`: ancora **NON ACCESSIBILE** (Desktop Commander: ENOENT).
- Nessun avanzamento dalle 02:40: `origin/main` sempre a 111431a, nessun branch nuovo, PR #73–#80 ferme all'11-11. La issue #81 (NXS-GK-001) è per GOKU, quindi non la tocco.
- Branch `ccr-26f03e64-jh9vyo` portato in fast-forward su `e6gyqd` (a88fd11). Suite macro MEG: **38/38 passano**.
- Nessuna missione Research eseguibile dal cloud. MEG attende la decisione sul 2024-07-05 e le barre M15 dal PC. Nessun lavoro inventato.
