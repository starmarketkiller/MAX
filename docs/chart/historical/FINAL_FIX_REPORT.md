# NEXUS-CHART-FINAL-FIX-01 — report finale

SHA applicativo da rivedere: **`e26e52831314e32b391a24bd09a97e5d47ab6f91`** (rami `dev/chart-final-fix-01` e `infra/chart-cumulative/final-fix-01`). I commit successivi toccano solo `docs/` (verifica: `git diff --name-only e26e5283 HEAD`). Candidato precedente preservato, intatto: `21661e8d` su `dev/chart-historical-expansion-01` (HEAD `28aaddad`) e `infra/chart-cumulative/release-01`. Nessun merge (`main` = `111431ad`), nessun deployment, nessuna modifica a Render, nessun costo, nessun accesso agli holdout. Safe Deploy `disabled_manually` prima e dopo i push.

| Voce | Stato |
|---|---|
| AUTHOR_PROVENANCE_STATUS | **VERIFIED** — backend già corretto (10/10 test, API reale inclusa); lacuna nell'interfaccia (ispettore geometrie) corretta; 2 controlli nel browser reale |
| MULTICHART_UNIT_TEST_STATUS | **DONE** — 99 nuovi test (252/252 nella suite frontend); mutazioni 16/17 uccise; **3 difetti reali trovati e corretti** |
| HISTORICAL_EVIDENCE_STATUS | **PACKAGE_READY (locale)** — 01_historical_data + browser + script; store autorizzato preparato a parte, **non trasferito** |
| REGRESSION_STATUS | **PASS sul nuovo SHA** (vedi §4); suite backend completa non rieseguita (nessuna modifica backend) |
| REVIEW_STATUS | **NOT_REVIEWED** (il nuovo SHA richiede la revisione finale) |
| RENDER_READINESS | **BLOCKED** (invariato) |
| LIVE_TRADING | **NOT_AUTHORIZED** |

## 1. Provenienza dell'autore — `AUTHOR_PROVENANCE.md`
Backend: l'importatore autenticato è registrato (`imported_by`), l'autore dichiarato è conservato a parte, `author_verified` è `false` per ogni oggetto importato anche se il file dichiara il contrario; l'hash garantisce solo l'integrità (file con autore falsificato e hash ricalcolato = accettato come integro, ma non autenticato). **Lacuna trovata:** l'ispettore delle geometrie stampava «autore X» senza distinguere. **Correzione:** helper unico `authorProvenance` (verificato solo se `author_verified === true`) usato da scheda evento e ispettore. Test: backend 10, frontend 6, browser reale 2 (`09 UI`, `10 UI`). Limite: la catena di custodia non è conservata oltre l'ultimo importatore.

## 2. Test multigrafico — `MULTICHART_UNIT_TEST_MATRIX.md`
Nuovi: `ChartPane` 40, `DiscoveryWorkspace` 39, `useDiscovery` 14, provenienza 6 = **99**; fixture sintetiche deterministiche. Tutti i 10 criteri richiesti coperti (matrice nel documento). **Difetti reali trovati dai test:**
1. `useDiscovery`: risposta obsoleta della sessione A sovrascriveva quella di B → corretto.
2. `ChartPane`: l'intervallo del riancoraggio veniva consumato dalle barre intermedie → corretto (`afterLoadRange`).
3. `ChartPane`: **dopo un cambio di timeframe la vista finiva sempre in coda** (la finestra da conservare veniva consumata da un effetto con barre obsolete) → corretto con una guardia. Dimostrato nel browser reale: `tools/chart_tf_window_browser_verify.mjs` **2/5 prima, 5/5 dopo** (stesso script).
**Cambio di comportamento visibile:** passando a un TF più fine con una finestra ampia, il bordo sinistro può far caricare pagine in più già all'apertura (es. XM M1: 2.500 barre invece di 1.500); il criterio P1 dello script di paginazione è stato adeguato (≥ 1.500 e storico non ancora completo) — resta 5/5, con catena completa = API (6.776). Mutante sopravvissuto: «correzione riancoraggio annullata» (la guardia successiva neutralizza la stessa corsa nell'ambiente jsdom); le due protezioni sono mantenute.

## 3. Evidenze storiche (pacchetto locale)
`C:\Users\User\ClaudeWork\NEXUS_CHART_FINAL_FIX_01\EVIDENCE_PACKAGE\` (indice `INDEX.md`, manifest SHA-256, registro delle redazioni) con: `h4_completeness_audit.json`, `calendar_rule_overreach.json`, manifest dello store e hash dei 172 file, TEMPLATE di autorizzazione, rapporti del verificatore (storico + nuova verifica, PASS: store invariato, manifest `acac8361…`), evidenze browser delle missioni precedenti e di questa, script e test. Store autorizzato (2 dataset, 182 file, 20,36 MiB) in `STORE_PACKAGE_STAGING_NOT_TRANSFERRED\`: copia locale, hash verificati contro l'originale, **non trasferita**. Non corretti (come richiesto): calendario storico, router Jarvis, altri miglioramenti rinviati.

## 4. Regressioni sul nuovo SHA (nessun risultato ereditato dal candidato precedente)
| Livello | Esito | Denominatore |
|---|---|---|
| Frontend (jest, build compila) | **252/252** | 20 suite (prima 153) |
| Backend Chart/geometria/Discovery/autorità/storico/provenienza | **301/301** | 10 file (prima 291) |
| Browser — Lab | 65/65 | |
| Browser — Geometry-01 | **66/66** (64 + 2 controlli UI della provenienza) | |
| Browser — paginazione | 5/5 | |
| Browser — Historical-Expansion | 43/43 | |
| Browser — finestra al cambio TF (nuovo) | 5/5 (prima della correzione 2/5) | |
| **Totale browser** | **184/184** | |
| Linux — workflow approvato (chart-only) | success | https://github.com/starmarketkiller/MAX/actions/runs/46279509759 |
| Linux — cumulativo | success, 3/3 job | https://github.com/starmarketkiller/MAX/actions/runs/46279509771 |
| · script approvato, fixture standard | 230/230; picco cgroup 77,2 MB | |
| · script approvato, fixture di scala (547 g) | 230/230; picco 138,6 MB = 25,8 % di 512 MiB; ridistribuzione 114,1 MB; OOM no | |
| · smoke geometrie/Discovery + isolamento | 23/23 (6 + 5 + 5 + 7) | |
Perché Linux è stato rieseguito: l'immagine Docker costruisce il frontend; il diff applicativo vs `21661e8d` è di **5 file frontend (+25/−11)**, **0 file backend, 0 file infrastruttura**. Un primo run su `9edafe57` è stato annullato perché la correzione n. 3 è arrivata dopo. Fixture Linux sintetiche: non provano la qualità dei dati reali; nessun browser su Linux.
Diff totale vs `21661e8d`: 19 file, +1.675/−12 (frontend applicativo 5, test 6, strumenti di verifica 3, docs 5).

## 5. Limiti residui
Sincronizzazione sospesa per 4 s dopo «vai all'evento» (invariata, non in ambito); orologio/calendario Dukascopy non verificati e regole 5/8 del calendario candidato troppo generali (non corretto); feed ≠ XM; solo bid; catena di custodia dell'autore limitata all'ultimo importatore; test unitari con stub (non sostituiscono il browser); suite backend completa non rieseguita (ultimo esito 1.402/1.405, 2 falli CRLF + 1 finding Jarvis registrato); finding Jarvis `test_shadow_mode_slow_router_…` aperto e non corretto; revisione indipendente del nuovo SHA mancante; Render non toccato (spazio, shell, trasferimento sconosciuti); autorizzazione di pubblicazione dei dati storici su Render **non concessa**.
