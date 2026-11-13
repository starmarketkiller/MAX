# JV-21 — Intelligenza personale

**Progetto:** 13 novembre 2026 (Europe/Rome). Nessun dato personale importato. Nessun accesso esterno acceso.

# NEEDS_OWNER_PROFILE_CONFIRMATION

Completamento del progetto: **9/9 documenti = 100%**. Record di profilo compilati: **0**. Memoria personale scritta: **0**.

All’inizio di questa richiesta il rapporto JV-21 era `REPORT_ABSENT`. L’identificativo non era assegnato. Questo documento è il progetto, non una prova che la memoria esista già.

`ConversationStore` resta la memoria operativa di sessione: campi fissi, TTL 24 ore, mai stato canonico. JV-21 non la sostituisce e non ci mette dentro la vita del proprietario. I fatti di task restano in coda e ledger.

## Decisioni aperte

1. Quali categorie del profilo il proprietario accetta di compilare.
2. Dove vive il file locale della memoria personale, fuori da `starmarketkiller/MAX`.
3. Se i promemoria futuri restano solo sul PC.

Finché la prima risposta non c’è, ogni campo resta vuoto o `UNKNOWN`. Nessuna inferenza è stata salvata.

## Prossimi tre passi

1. Il proprietario conferma o rifiuta le categorie in `OWNER_PROFILE_SCHEMA.md`.
2. Solo dopo, un pilota può creare un profilo vuoto in una directory locale non pubblicata.
3. I worker continuano a ricevere solo il sidecar della task, come nel JV-20, dove `stored_memory` è rimasto `null`.
