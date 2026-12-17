# Registro master: delta del 2026-12-17 (Claude, Trading/Research)

Delta separato: nessun sistema di aggiornamento concorrente del registro master raggiungibile; il registro non viene sovrascritto. Questo delta segue `DELTA_2026-12-16_CLAUDE_MEG_FOMC_CALENDAR.md` (stesso branch, ripreso da `ccr-26f03e64-7rtqiz`).

## Contesto recuperato
- Archivio `C:\Users\User\ClaudeWork\`: **NON ACCESSIBILE** (Desktop Commander: path NOT_FOUND, gira nel container). Solo repo.
- `origin/main` invariato a 111431a (2026-10-30). PR aperte #10–#80 invariate dal 2026-11-11; non toccate.
- Unico avanzamento dall'ultimo run: il commit FOMC di Claude del 2026-12-16 (branch `ccr-26f03e64-7rtqiz`, non mergiato).

## Tentativo bloccato
- NFP/CPI da mirror/archivi web delle pagine BLS: **bloccato dal controllo di sicurezza dell'ambiente** (bls.gov rifiuta i client cloud). Non riprovato per altre vie. Il calendario NFP/CPI resta una decisione owner (vedi delta 12-16, punto 1).

## Missione eseguita: guardia di copertura del calendario MEG
- Difetto trovato: `run_experiment` accettava un calendario privo di un intero tipo di evento. Il CSV FOMC committato ieri sarebbe passato sull'ipotesi a tre eventi: popolazione cambiata in silenzio e giorni NFP/CPI usabili come giorni di controllo (contaminazione dei controlli).
- Fix: `calendar_loader.assert_event_coverage` + chiamata nel runner prima di leggere le barre; per `combined_discoveries` controlla discovery_a e discovery_b separatamente. Nessun parametro del prereg cambiato (`params_sha256` invariato); cambia solo `code_sha256`, nessun run reale esistente.
- Test: `server/tests/test_macro_event_gate_coverage.py` (4 test). Suite macro: 31/31 passano. Senza il fix 2 dei nuovi test falliscono (verificato).

## Classificazione
- **PROGRESSO REALE** (affidabilità/fail-closed). Testato su fixture e CSV reale FOMC; nessun run su barre reali.

## Handoff
- **Owner**: decisione NFP/CPI (a: date ALFRED + 08:30 marcate per convenzione; b: lettura pagine BLS dal PC). Finché manca, MEG non può girare (ora anche il runner lo impedisce).
- **VEGETA**: revisione di `fomc_statements.py` (12-16) e di questa guardia.
- **PC**: barre M15 bid/ask XAUUSD per gli split.

## Lessons learned
- Un filtro `event_types` che accetta un sottoinsieme non vuoto è uno scope change silenzioso: la copertura va verificata per split, non solo "almeno una riga".

## Percentuali (proposta, non certificate)
- MEG preparazione: 75% (invariata). Implementazione codice: ~96%. Integrazione verificata: 0%.
- Maturità: invariata, `EXPLORATORY_ONLY`.
