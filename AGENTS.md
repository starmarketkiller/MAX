# NEXUS — istruzioni per qualunque agente (Claude, Cursor, Codex, Jarvis, GOKU, VEGETA, modelli locali)

Questo file e' un **puntatore**, non una fonte di conoscenza. Non crea memoria, Vault o orchestratori nuovi. Stato: candidato di integrazione `integration/master-unification-01` (non ancora nel branch canonico; `origin/main` e' fermo al 2026-10-30).

## Prima di iniziare una missione
1. Leggi i registri ESISTENTI, non ripartire da zero:
   - Piani/stato per ricerca: `server/jarvis_v1/research_backlog.py` (`RECONCILED`, `DEPARTMENTS`, `IMPLEMENTATION_ORDER`) — una voce per ricerca con stato (IMPLEMENTED_USED / IMPLEMENTED_NOT_INTEGRATED / PARTIAL / TO_IMPLEMENT / TO_QUALIFY / SUPERSEDED / REJECTED / BLOCKED / SOURCE_INACCESSIBLE).
   - Indice globale della ricerca: `server/jarvis_v1/global_research_index.json` (21 famiglie; **2.837 unita' di catalogo** e **5.126 righe di matrice sono granularita' diverse: non sommarle**) e `server/jarvis_v1/family_coverage.json`.
   - Riconciliazione storica (fuori dal repository): `C:\Users\User\ClaudeWork\NEXUS_MASTER_RECONCILIATION_01\` (registro MASTER_KNOWLEDGE_REGISTRY.jsonl, matrice semantica, crosswalk implementazioni, FINAL_REVIEW_02 non applicato).
   - Inventario dei branch e delle linee di lavoro: `C:\Users\User\ClaudeWork\NEXUS_MASTER_UNIFICATION_01\` (BRANCH_INVENTORY.csv, INTEGRATION_LOG.csv, UNCOMMITTED_WORK_PRESERVATION.csv).
2. Conoscenza locale (Vault Obsidian): `C:\Users\User\ClaudeWork\MAX\vault`. Il repository ne traccia solo una parte: **non assumere che Vault e repository coincidano**. Le note locali non tracciate sono riservate: non pubblicarle.
3. Recupero selettivo, mai l'intero Vault nel prompt: `jarvis_v1.vault_context.build_context_pack(query)`; lettura di un file consentito via MCP: `server/jarvis_v1/file_mcp_server.py` / `mcp_read.py`.

## Regole permanenti (gate)
Render NO-GO · trading live NO-GO · F2, MetaTester, Desktop Commander, dati originali, credenziali e holdout restano gate permanenti · nessun push, merge nel branch canonico o deploy senza autorizzazione esplicita · nessun secondo Vault, memoria o orchestratore · budget aggiuntivo 0 EUR (solo interfacce native degli abbonamenti) · una ricerca non e' validata perche' indicizzata: distingui indicizzazione, acquisizione, riconciliazione e validazione · un conteggio MISSING e' un limite superiore, non la prova di un'assenza.

## Al termine
Registra l'esito nel registro esistente (`research_backlog.RECONCILED`) con stato e fonte; non creare un registro parallelo. Se aggiungi codice, non lasciarlo non tracciato: i test committati non devono dipendere da file non committati.
