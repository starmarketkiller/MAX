# Preparazione Render (preflight) — PREPARATO, NON APPLICATO

Nulla di quanto segue è stato eseguito su Render, nessuna variabile Render è stata modificata, nessun record o dato è stato pubblicato. Ogni passo richiede l'approvazione separata dell'owner.

## 1. Due autorizzazioni distinte
| | Ricerca locale (già concessa) | Pubblicazione su Render (**non concessa**) |
|---|---|---|
| Cosa | uso della partizione `development_discovery` sul PC di sviluppo, con la guardia `PHASE7_PARTITIONS` (record di sviluppo `server/chart_authorization.json`, decisione D2) | copia dello store derivato (21 MB) su un servizio esposto + record `EXPLICIT_WINDOWS` installato dall'operatore |
| Strumento | guardia del codice | `chart-authority publish` (accetta **solo** `EXPLICIT_WINDOWS`) + `install-store` |
| Effetto | nessun dato lascia il PC | i dati derivati Dukascopy diventano leggibili dagli utenti autenticati del servizio |
Il permesso di ricerca locale **non** implica la pubblicazione: i dati Dukascopy sono dati di terzi derivati e non vanno nel repository pubblico né in artefatti CI.

## 2. Record di autorizzazione esplicito (da approvare)
File: `docs/chart/historical/chart_authorization.persistent.cumulative.TEMPLATE.json` — sha256 `d68760bd5f9cbf87657e44d9aea54acccea5b3372b18534e846949274a51c6ab`.
- `DUKASCOPY_XAUUSD_PHASE7`: una sola finestra `2023-02-04T00:00:00Z → 2024-08-04T00:00:00Z` (fine esclusiva) = `development_discovery` dichiarata 2023-02-04 → 2024-08-03 nel `partition_manifest_v1.json` (confini canonici). Test (4) dimostrano: coincide con la partizione, non interseca `development_internal_validation`, `locked_validation`, `final_holdout` né il sigillo; la guardia reale ammette 2023-02-04, 2023-12-31, 2024-08-03 e nega 2023-02-03, 2024-08-04, 2025-06-01, 2026-03-01 e le richieste a cavallo del confine.
- `XM-GOLD-2026-11-16-20`: invariato rispetto al record di sviluppo.
- Il campo `decision_ref` è un segnaposto: l'owner deve sostituirlo con il riferimento reale della decisione prima della pubblicazione (cambia l'hash).

## 3. Store e hash
| Voce | Valore |
|---|---|
| Dataset | `DUKASCOPY_XAUUSD_PHASE7`, 9 timeframe, 172 file |
| Dimensione | 21.079.031 B (20,1 MiB) |
| sha256 `manifest.json` dello store | `acac83617ae36063f43847fc119f0f5eea8c5115a52f6989ff00d38d7198b4a2` |
| sha256 del `transfer_manifest.json` (solo nomi + hash, nessun dato) | `3e5abbbd55935cc6279c133e964f85f15783513500f6f03e3777a37c818950c8` |
| Riproduzione | `python tools/make_transfer_manifest.py --store <store> --dataset DUKASCOPY_XAUUSD_PHASE7 --out transfer_manifest.json` (il manifest è sul PC in `NEXUS_CHART_CUMULATIVE_RELEASE_01/preflight/`) |
Verifica indipendente già eseguita: `tools/verify_historical_store.py` PASS 13/13 (ri-aggregazione, hash di segmento, ri-derivazione dai tick su 16 giorni).

## 4. Procedura di installazione dell'operatore (root nel container Render)
1. **Prima**: misurare lo spazio (`df -h /data`); procedere solo con ≥ 200 MB liberi (store 21 MB; ×2 durante l'aggiornamento; +21 MB di rollback; DB SQLite KB–MB).
2. Backup (vedi §5).
3. Trasferire lo store (`DUKASCOPY_XAUUSD_PHASE7/…`) in una cartella temporanea di `/data` con un canale **privato**; il canale è una decisione dell'owner (shell/SCP del piano Render non ancora verificati). Non pubblico, non nel repository.
4. `chart-authority install-store --from <cartella> --manifest <transfer_manifest.json> --manifest-sha256 3e5abbbd…8950c8` — rifiuta hash/byte non conformi, file extra, percorsi non ammessi; scrive in staging e rinomina.
5. `chart-authority publish --file <record approvato>`; poi `chart-authority verify` e `status`.
6. Prova HTTP: login; `/api/chart/sources` elenca il dataset; H4 completo = **2.393 barre** (≤ 5000 per richiesta); 403 per 2024-08-04 e per qualunque finestra sigillata; `/api/ready` sano.
7. Soglie: RSS < 450 MiB dopo 20 minuti con 4 grafici; nessun 5xx.

## 5. Backup e rollback
- Backup (prima di ogni modifica): `sqlite3 /data/nexus.db ".backup /data/backup_<UTC>/nexus.db"`; copia di `/data/chart_store`, `/data/chart_auth`, `/data/.chart_authority_ledger`; copia **fuori** da Render a cura dell'operatore.
- Rollback dati: `chart-authority revoke` (persistente ai restart, FIX-02) e/o reinstallazione dello store precedente con `install-store`.
- Rollback immagine: ridistribuzione dell'immagine precedente sullo stesso volume (provata in CI: `16eff18b`, scenario RB del workflow approvato); lo schema SQLite cresce solo con migrazioni additive.
- Criteri di rollback: `/api/ready` non sano; 5xx > 1 % su `/api/chart/*` in 10 minuti; RSS > 450 MiB; `SEGMENT_HASH_MISMATCH`.

## 6. Funzionalità NEXUS già presenti sul servizio
Verificate **solo su immagine Docker Linux e in locale, non su Render**: avvio, `/api/health`, `/api/ready`, login, accesso anonimo negato (401), modalità demo disabilitata (403), scrittura DB e file propri nell'utente applicativo; suite backend completa locale (vedi report finale). Il servizio Render reale non è stato toccato né interrogato.

## 7. Checklist dell'operatore (tutte aperte)
- [ ] Decisione dell'owner sulla pubblicazione dei dati derivati Dukascopy (sì/no, periodo, utenti).
- [ ] `decision_ref` reale nel record; ricalcolo e registrazione dell'hash.
- [ ] Decisione sul calendario candidato (difetto regole 5/8, `H4_COMPLETENESS_AUDIT.md` §4) prima di pubblicare o accettare la dicitura "calendario non verificato".
- [ ] Spazio libero reale `/data` ≥ 200 MB; shell root; canale di trasferimento privato.
- [ ] Possibilità di deployare un commit fuori da `main` (ramo `release/…`) o processo scelto dall'owner; Safe Deploy resta disabilitato.
- [ ] Review indipendente del cumulativo (NOT_REVIEWED).
- [ ] Rimozione del B64 monouso dopo il bootstrap (contratto FIX-02); nessuna nuova variabile Render.
