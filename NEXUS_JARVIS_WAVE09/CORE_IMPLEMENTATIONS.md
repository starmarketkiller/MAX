# Implementazioni

| Pezzo | Esistente riusato | Aggiunta | Prova |
|---|---|---|---|
| Riepilogo | `tasks`, `next_unlock`, `decisions` | `chief.brief` | Attività, 18 blocchi documentati, due decisioni pendenti, data massima delle fonti |
| Feed | `mobile.feed.project` e `parse_event` | `events.feed_from_index` | Carte decisionali. I conteggi verificati restano vuoti, non zero |
| Proposte | Nessun compilatore che chiama il modello | `proposals.compile_request` | `PROPOSED` oppure `DENIED`, `executed` falso |

Il riepilogo non inventa lo stato live. Le carte del feed hanno evidenza `unverified` e la limitazione «Rapporto storico». La proposta protetta, per esempio una richiesta che nomina il Vault o un invio, resta negata e non scrive.
