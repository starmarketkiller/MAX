# NEXUS — istruzioni per qualunque agente (Claude, Cursor, Codex, Jarvis, GOKU, VEGETA, modelli locali, Aider, OpenCode)

Questo file e' un **puntatore**, non una fonte di conoscenza: non crea memoria, Vault o orchestratori nuovi. Stato: candidato di integrazione `integration/master-unification-01` (locale, non pubblicato; `origin/main` e' fermo al 2026-10-30).

## 1. Conoscenza comune (anche con worktree diversi)
- **Vault canonico:** `C:\Users\User\ClaudeWork\MAX\vault`. Il repository ne traccia solo una parte: non assumere che coincidano. Da un worktree diverso imposta `NEXUS_KNOWLEDGE_ROOT=C:\Users\User\ClaudeWork\MAX` prima di usare Jarvis o gli strumenti sotto: cosi' leggi il Vault comune e non la copia tracciata del tuo worktree.
- **Recupero locale in sola lettura (usalo PRIMA di ogni missione):** `python tools/nexus_knowledge_query.py "<argomento>"` — restituisce note con `id` (percorso@sha256), versione, etichetta epistemica e snippet sanificato (wrapper di `jarvis_v1.vault_context`, nessun indice nuovo). Stato di un piano: `python tools/nexus_knowledge_query.py --plan <id>`.
- **Indice e piani:** nel Vault `04-System/Master Unification 2026-12/` (`00 INDEX`, `01 Piano di Continuazione per Priorita'`, `02 Indice Ricerca per Famiglia`, `03 Mappa Consegne di Missione`, `05 Protocollo di Accesso Agenti`); nel codice `server/jarvis_v1/research_backlog.py` (`RECONCILED`) e `server/jarvis_v1/global_research_index.json` (2.837 unita' di catalogo e 5.126 righe di matrice hanno granularita' diversa: non sommarle).
- **File singoli via MCP:** `server/jarvis_v1/file_mcp_server.py` espone UN solo file legato dal processo padre (max 8 KB): una connessione non e' un'autorizzazione.

## 2. Riservatezza
- Le note locali non tracciate e l'archivio ChatGPT originale NON vanno inviati ad agenti remoti. A Cursor/Codex/altri servizi esterni invia solo estratti sanificati richiesti dalla missione. `owner_packet` rifiuta richieste che coinvolgono Vault, holdout o trading live: non aggirarlo.
- Nessuna credenziale nei rapporti. Un token di bridge compare in una nota storica dell'incidente 13/08: e' oscurato in questo candidato e va **ruotato**.

## 3. Gate permanenti
Render NO-GO · trading live NO-GO · F2, MetaTester, Desktop Commander, dati originali, credenziali e holdout restano gate permanenti · nessun push, merge nel branch canonico o deploy senza autorizzazione esplicita · budget aggiuntivo 0 EUR (solo interfacce native degli abbonamenti) · risorse del PC: nessun nuovo carico pesante se commit >= 92% o RAM disponibile < 1.500 MiB; un solo processo pesante alla volta (PC-OPT-01/02) · importare o indicizzare non e' validare; `MISSING` e' un limite superiore.

## 4. Lavoro
Leggi i registri esistenti, non ripartire da zero; registra l'esito in `research_backlog.RECONCILED`, non in registri paralleli; non lasciare codice non committato: i test committati non devono dipendere da file non tracciati. Test: raggruppa i file di test, `pytest --basetemp <cartella scrivibile>`, un gruppo alla volta.

## Lavori pesanti (RAM)
Suite di test complete, benchmark, inferenza di modelli locali e simili vanno lanciati cosi': `python tools/nexus_heavy_run.py --wait 600 -- <comando>`. Ammette il lavoro solo con commit < 92% e RAM disponibile >= 1500 MiB (soglie PC-OPT), un solo lavoro pesante alla volta sull'host, misura sconosciuta = nessun avvio. Non uccidere processi altrui: un modello Ollama si scarica con `ollama stop <modello>`; MetaTester, Desktop Commander e le sessioni attive non si toccano. I test vanno eseguiti per gruppi (6 file) con `--basetemp` scrivibile.
