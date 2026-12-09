# NEXUS-CHART-CUMULATIVE-RELEASE-01 — report finale

Candidato testato: **`21661e8da167fec7aae2f930725bf3ff955a8231`** sui rami `dev/chart-historical-expansion-01` e `infra/chart-cumulative/release-01`. Commit successivi sono solo documentazione (verificato: `git diff --name-only 21661e8d HEAD` contiene solo `docs/`). Nessun merge, `main` invariato (`111431ad`), Safe Deploy `disabled_manually` prima e dopo i push, nessuna variabile Render, nessun dato reale pubblicato, nessun costo.

| Voce | Stato |
|---|---|
| CUMULATIVE_CANDIDATE_STATUS | **READY_FOR_REVIEW** (non rivisto): 4 strati + FIX-02 per costruzione, manifest in `cumulative_candidate_manifest.json` |
| LINUX_RUNTIME_STATUS | **PASS** sul candidato: 3/3 job cumulativi + workflow approvato (vedi §2); un primo run è FALLITO per un limite del controllo (§2) |
| DATA_QUALITY_STATUS | **PASS_WITH_LIMITATIONS**: riconciliazione esatta; 509/2.393 (21,27 %) non complete classificate; difetto regole calendario trovato, non corretto (§3) |
| RESOURCE_STATUS | misurato su Linux cgroup 512 MiB: picco 138,5 MB (25,8 %) con store di scala; Windows in `RESOURCE_ASSESSMENT.md` |
| REVIEW_STATUS | **NOT_REVIEWED** (verifica dell'autore) |
| RENDER_PREFLIGHT_STATUS | **PREPARED_NOT_APPLIED** (`RENDER_PREFLIGHT.md`, record + hash + manifest + checklist) |
| RENDER_READINESS | **BLOCKED** (decisioni dell'owner, spazio reale, review, calendario) |
| LIVE_TRADING | **NOT_AUTHORIZED** |

## 1. Candidato (Fase 01)
Catena lineare: FIX-02 `7bd569ba` → Geometry-01 `75c2bd5f`/`4c12c959` → Multiscale `f264a705` → Historical `d6edeb16` → candidato `21661e8d`. Tutti antenati del candidato; nessun ramo precedente è stato modificato né riscritto.
Diff vs FIX-02: 52 file, +7.939/−3 (frontend 15, tools 13, docs 12, server 6, test 4, workflow 1). **File infrastrutturali approvati cambiati: 1** — `tools/docker_runtime_http.py` (controllo M15 con limite API 5000: identico quando M15 ≤ 5000; con più barre attende `min(N, 5000)` e `has_more`). `docker-entrypoint.sh`, `chart_authority_ctl.py`, `chart_guard.py`, `chart_store.py`, `chart_api.py`, Dockerfile, `docker_runtime_verify.sh`: **0 differenze**.

## 2. Linux/Docker (Fase 02) — risultati originali
| Run | URL | Esito |
|---|---|---|
| Approvato (chart-only), candidato `21661e8d` | https://github.com/starmarketkiller/MAX/actions/runs/46265532175 | success |
| Cumulativo, candidato `21661e8d` | https://github.com/starmarketkiller/MAX/actions/runs/46265532169 | success (3/3 job) |
| Approvato (chart-only), `d6edeb16` | https://github.com/starmarketkiller/MAX/actions/runs/46182169149 | success |
| Cumulativo, `d6edeb16` (**fallito**) | https://github.com/starmarketkiller/MAX/actions/runs/46182169253 | failure: scala 218/230 |
Il primo cumulativo è fallito solo nel job di scala: 12 occorrenze dello stesso controllo `ohlc_m15_limit5000_*` che presupponeva ≤ 5000 barre M15 (la fixture di scala ne ha 35.972; l'API risponde correttamente con 5000). Difetto del controllo, non del prodotto; corretto nel verificatore e rieseguito. Evidenze di entrambi i run conservate.
Candidato (run 46265532169):
- Script approvato, fixture standard (30 giorni M1 sintetici): **230/230**, OOM no, picco cgroup 77,2 MB, VmHWM 85,1 MB.
- Stesso script, fixture sintetica di SCALA (547 giorni, 539.580 M1, H4 2.425): **230/230**, paginazione completa di tutti i 9 TF (es. M1 539.580, H4 2.425), 120×8 richieste concorrenti OK (53,6 s), cgroup 512 MiB: corrente 124,3 MB, **picco 138,5 MB (25,8 % del limite)**, VmHWM 127,9 MB, dopo ridistribuzione picco 114,3 MB, OOMKilled=false, RestartCount=0.
- Smoke geometrie/Discovery: scrittura 6/6; dopo `docker restart` 5/5; dopo ridistribuzione stessa immagine/stesso volume 5/5; **isolamento tra due utenti 7/7** (l'altro utente non legge sessione, geometria, evento, export, ricerca; non scrive; l'elenco non la contiene). Totale 23/23. Memoria: 48,6 MiB (9,5 %).
- Rollback con l'immagine LIVE (`16eff18b`) sullo stesso volume + roll-forward, upgrade dal layout storico, fail-closed e scenari di permessi: inclusi nei 230 controlli dello script approvato (dati chart preservati dopo il rollback).
**Limiti:** le fixture sono SINTETICHE: provano build, avvio, autorità, paginazione, memoria e persistenza, **non** la qualità dei dati reali. Nessun browser su Linux: il comportamento con quattro grafici nel browser è verificato solo su Windows (Lab 65/65, storico 43/43, Geometry-01 64/64); su Linux sono provati i client concorrenti del backend. Nessuna CPU/latenza di Render.

## 3. Qualità storico (Fase 03) — `H4_COMPLETENESS_AUDIT.md`
2.393 = 1.884 COMPLETE (78,73 %) + 456 PARTIAL + 53 GAP; Σ minuti 530.331 = M1; identità presenti+mancanti+bordo = 2.393×240 esatta. Le 509 non complete: 219 solo pausa giornaliera, 135 solo weekend, 78 pausa+minuti isolati, 32 solo minuti isolati, 28 festività, 8 weekend+isolati, 4 Venerdì Santo, 3 buchi infragiornalieri (10, 54, 11 min), 2 di bordo copertura. Sensibilità ipotetica con calendario verificato: 94,27 % (non usabile come qualità, non applicata). **Difetto:** le regole 5 e 8 del calendario candidato (73 h) sovra-spiegano minuti reali: 33 barre PARTIAL sarebbero GAP; **0 effetto sui COMPLETE**. Nessuna regola modificata.

## 4. Render (Fase 04)
Preparato, non applicato: record esplicito (sha256 `d68760bd…c6ab`, finestra 2023-02-04 → 2024-08-04 esclusivo = confini canonici del manifest), store 172 file/21.079.031 B, hash del manifest dello store `acac8361…b4a2` e del transfer manifest `3e5abbbd…50c8`, spazio, backup, rollback, checklist. Autorizzazione di ricerca locale ≠ autorizzazione alla pubblicazione su Render.
Verifica funzioni NEXUS esistenti: suite backend completa locale **1.402 passati, 2 falliti, 1 saltato** (1.405 totali = 99,79 % passati). I 2 falliti (`test_contextual_edge_phase1_foundation`, hash di preregistrazione) dipendono dall'estremo-riga del checkout Windows (indice LF, copia di lavoro CRLF): non toccano il Chart e non indicano regressioni; non ri-eseguiti su Linux. Il servizio Render reale non è stato interrogato.

## 5. Residuo funzionale (Fase 05)
**Limite:** dopo "vai all'evento" la propagazione fra pane collegati è sospesa 4 s (`suppressUntil`), per evitare che i pane sincronizzati sovrascrivano le finestre per-scala; un trascinamento entro 4 s non si propaga agli altri pane (si propaga dai 4 s in poi). Non è una perdita di dati né di geometrie.
**Correzione circoscritta possibile (NON applicata, nessun nuovo ciclo):** azzerare `suppressUntil.current` al primo `pointerdown`/`wheel` dell'utente su un pane (catturato dal contenitore dell'area di lavoro), invece di attendere il tempo fisso. Rischio: basso (una riga nel gestore + un ascoltatore); i controlli da rieseguire sono il Lab (65, in particolare 05c e 10 «finestra propria per scala»), lo storico (43) e Geometry-01 (64). Stima ≈ 20 minuti di verifica locale.

## 6. Condizioni residue
Autorizzazione separata dell'owner per: qualunque deployment; pubblicazione dello store/record; decisione sul difetto del calendario; review indipendente; spazio e canale di trasferimento su Render; decisione sulla correzione §5. Limiti permanenti: orologio/calendario Dukascopy non verificati, solo bid, feed ≠ XM, nessuna qualità dei dati reali provata da fixture sintetiche.
