# Mappa delle capacità esistenti

Funzione desiderata, componente, gap, dipendenza, prova, autorizzazione. Nessun secondo dispatcher, ledger o archivio.

| Funzione | Componente | Gap | Dipendenza | Prova | Autorizzazione |
|---|---|---|---|---|---|
| Chat desktop | `desktop/window.py`, `session.py` | Streaming e timeout non collaudati dall'utente | Gateway PID 1504 | Risposta completa osservata | Già in uso. Non è un PASS |
| Identità Jarvis | Prompt in `LocalBridge/nexus_local_inference_gateway.py` | La frase di stasera non è stata riportata | Stesso gateway | Probe automatico della wave 06, non questo collaudo | Nessuna modifica al gateway |
| Stato progetti | `awareness/skills.py`, tab Stato | La chat non riceve il pacchetto | Coda assente | `QUEUE_ABSENT` già contato nel 3/10 | Lettura sola se la skill è chiamata |
| Conoscenza documentale | `project_bridge.py` | Spento. 249 non concessi | Sì del proprietario | Test sintetici | `NEEDS_USER_AUTHORIZATION` |
| Cinque domande | `consciousness.py` | Senza fatti autorizzati risponde UNKNOWN | Ponte acceso | Test sintetico | Non collegato alla finestra |
| Grafo evidenze | `evidence_link.py` | Non persiste e non legge i report | Fatti forniti dal chiamante | Contraddizione sintetica | Nessun database |
| Memoria decisionale | `decision_record.py` | Non scrive sul disco JV-21 | Conferma esplicita | Test del rifiuto di import | Conferma del proprietario |
| Profilo | `profile_store.py` | Quattro categorie, chat esclusa | Salva manuale | Test esistenti | Già il percorso del proprietario |
| Permessi | `desktop/permissions.py` | Autonomia massima 2 | Nessuna | Test della wave desktop | Non allargare |
| Coda e ledger | `orchestrator_v1` | File assenti | Non crearli qui | Assenza verificata | Dispatcher spento |
| Handoff agenti | JV-19, JV-20, `dispatch/` | Solo sintetico | Confine Windows non dimostrato per Aider | Test sotto `%TEMP%` | Worker reale non autorizzato |
| Radar | Cartelle `NEXUS_AGENT_RADAR_*` | Documenti non letti | Stesso sì dei cinque, se inclusi | Solo metadati | Non concessi |
| Control Center | `NEXUS_CC00`, `NEXUS_CC01` | Non modificato e non letto | Sì separato | Metadati del 11 novembre | Vietato toccarlo |
| Trading e MT5 | Fuori dal ponte | Non aperti | — | Nessuna | Vietato |
