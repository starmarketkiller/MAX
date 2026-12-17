# Fonti per lo storico CPI, NFP, FOMC e PCE

Inventario al 2026-10-11. Nessun dato è stato scaricato, nessun servizio acquistato. Il calendario di `/api/calendar` è `SYNTHETIC_DEMO` e non vale come evidenza.

Raggiungibilità provata da questo container cloud (solo `HEAD`/pagina indice). Il PC può avere esiti diversi.

| Evento | Cosa serve | Fonte ufficiale | Costo e accesso | Da qui | Note |
|---|---|---|---|---|---|
| CPI | data e ora di pubblicazione | BLS, calendario e archivio release (`bls.gov/schedule/news_release/cpi.htm`, archivio news release CPI) | gratuito | **403** (BLS blocca client non browser) | ora convenzionale 08:30 New York, **non verificata da qui** |
| CPI | valore actual (prima pubblicazione) | ALFRED (St. Louis Fed), serie CPIAUCSL e CPILFESL con le vintage | gratuito, chiave API con registrazione | web: nessuna risposta; API: **400** senza chiave (host raggiungibile) | serve la vintage del giorno di uscita, non il valore rivisto |
| CPI, NFP | valori | BLS Public Data API v2 (`api.bls.gov`) | gratuito; senza chiave limiti giornalieri bassi, chiave gratuita con registrazione | **200** | dà i valori, non gli orari; i valori sono rivisti |
| NFP | data e ora | BLS Employment Situation, calendario e archivio | gratuito | **403** | ora convenzionale 08:30 New York, non verificata da qui |
| NFP | actual alla prima uscita | ALFRED, serie PAYEMS (vintage) | gratuito, chiave | come sopra | la prima stima viene rivista nei due mesi successivi |
| PCE | data e ora | BEA, Personal Income and Outlays (`bea.gov/news/schedule`, archivio release) | gratuito | **200** | **08:30 verificata** sulla pagina BEA il 2026-10-11 |
| PCE | valori | BEA API (NIPA) oppure ALFRED (PCEPI, PCEPILFE) | gratuito, registrazione (UserID BEA o chiave FRED) | BEA 200; FRED API raggiungibile | — |
| FOMC | date delle riunioni | Fed, `federalreserve.gov/monetarypolicy/fomccalendars.htm` | gratuito | **200** | elenca le date, non l'ora |
| FOMC | ora dello statement | comunicati Fed (`newsevents/pressreleases/monetaryYYYYMMDDa.htm`) | gratuito | **200** | **"For release at 2:00 p.m."** verificato su 2025-01-29 e 2025-09-17; va letto per ogni riunione, non assunto |
| Tutti | forecast/consensus | nessuna fonte ufficiale gratuita | consensus Bloomberg/Reuters a pagamento; Forex Factory e Investing.com hanno termini d'uso che limitano lo scraping | Forex Factory **403** | non usare senza licenza chiara |
| Tutti | actual, forecast, previous con orario | calendario economico MetaQuotes dentro MT5 (`CalendarValueHistory`) | incluso nel terminale | solo dal PC | funziona sul terminale, non nel Strategy Tester; serve uno script di export dedicato (non scritto) e una verifica dei termini MetaQuotes |

## Regole per costruire lo storico

1. Una riga per pubblicazione, con il formato di `release_time.py` (`REQUIRED_COLUMNS`): evento, periodo di riferimento, data e ora locali, fuso, URL della fonte, istante di lettura.
2. Data e ora vanno lette dall'archivio della singola pubblicazione, non dedotte dal calendario pianificato. Le uscite possono slittare (per esempio per chiusure del governo federale).
3. `actual` è il valore della prima pubblicazione (vintage ALFRED del giorno), non quello rivisto.
4. `forecast` resta vuoto se non c'è una fonte con licenza. Un forecast senza `forecast_source` è rifiutato da `validate_rows`.
5. La conversione UTC ed Europe/Rome la fa `to_utc_and_rome`. Nelle settimane di disallineamento DST (marzo e ottobre/novembre) un'uscita delle 08:30 di New York cade alle 13:30 di Roma invece che alle 14:30: `dst_mismatch` la marca.
6. Allineamento con il prezzo: la barra M15 che contiene `release_utc` è quella dell'evento. Le barre del Behavior Lab sono in UTC, quindi non serve altra conversione.

## Stato dello storico (2026-12-17)

| Evento | Stato | File |
|---|---|---|
| FOMC_STATEMENT | **SOURCED** — 24 statement 2023-02-04 → 2026-02-04, ora letta pagina per pagina ("For release at 2:00 p.m. EST/EDT", etichetta DST verificata contro America/New_York). Esclusa la release 2025-08-22 (Longer-Run Goals, 10:00, non è uno statement di riunione). | `sourced/fomc_statements_sourced.csv`, rigenerabile con `python -m macro_calendar_v1.fomc_statements --start 2023-02-04 --end 2026-02-04 --out ...` |
| NFP | **SOURCED** — 33 release (rilascio 2023-02-04 → 2026-02-04). Ora letta release per release dalla riga d'embargo del PDF BLS originale ("embargoed until 8:30 a.m. (ET) Friday, ..."), archiviato su FRASER (St. Louis Fed); data PDF = `dateIssued` FRASER, giorno della settimana e mese del titolo controllati. **Lacuna nota: giugno 2024 (uscito 2024-07-05) manca su FRASER**, lasciato assente. Ottobre 2025 non ha release propria (shutdown). | `sourced/nfp_cpi_sourced.csv`, rigenerabile con `python -m macro_calendar_v1.bls_releases --start 2023-02-04 --end 2026-02-04 --out ...` |
| CPI | **SOURCED** — 35 release, stesso metodo. Ottobre 2025 non pubblicato (shutdown). | come sopra |
| MEG (tre eventi) | **unione esatta** dei due file sopra (92 righe), passa `assert_event_coverage` su discovery_a, discovery_b, internal_validation. | `sourced/meg_nfp_cpi_fomc_sourced.csv` |

Verifica incrociata: tutte le 68 date NFP/CPI coincidono con le date di release ALFRED (rid=50, rid=10). Le date ALFRED in più sono revisioni annuali (benchmark, fattori stagionali) e 2024-07-05, cioè la lacuna di giugno 2024.

FRASER rifiuta client con User-Agent personalizzati o da browser: il builder usa lo User-Agent di default di `urllib`.

Decisione aperta (owner/VEGETA): il 2024-07-05 è un giorno NFP senza riga. Così com'è può comparire come giorno di controllo per eventi del venerdì in discovery_a (contaminazione verso lo zero). Opzioni: (a) leggere il PDF di giugno 2024 dal PC (bls.gov) e aggiungerlo; (b) escludere la data dai controlli con una regola scritta prima del run. Nessuna delle due è stata applicata qui.

Impatto misurato (2026-12-17, `macro_event_gate_v1.control_audit --day 2024-07-05`, testato in `server/tests/test_macro_event_gate_control_audit.py`): il 2024-07-05 entra nei controlli di **un solo evento**, NFP 2024-08-02 in discovery_a (47 eventi), come 4° controllo su 4 (gli altri: 07-26, 07-19, 07-12). Con (a) o con (b) quel controllo diventa 2024-06-28: le due opzioni danno controlli identici e differiscono solo perché (a) aggiunge il 2024-07-05 come evento NFP (17 → 18 in discovery_a). Nota: il 2024-07-05 è il venerdì dopo il 4 luglio, giornata di liquidità ridotta. Nessun effetto su discovery_b e internal_validation.

## Cosa manca per iniziare

Una chiave FRED (gratuita, registrazione a nome dell'utente) per le vintage ALFRED, e un accesso da browser o dal PC alle pagine BLS. Senza queste due cose CPI e NFP non hanno un orario verificato né un actual alla prima uscita.
