# Gate di sicurezza e approvazione

## Policy proposta, spenta

Questa tabella non sostituisce `ROUTING_POLICY_V1` e non viene letta dal router. È il criterio da applicare quando il routing sarà autorizzato. Il piano Radar 03 resta spento e ha la precedenza sul costo: locale prima, poi un cloud gratuito già autorizzato, poi un low-cost con tetto, poi una review premium con un sì.

| Classe di task | Assegnazione proposta | Gate |
|---|---|---|
| Ricerca pubblica a basso rischio | L’agente economico con `integration_status` reale e `cost_class` più basso | Dati sintetici o già pubblici. Nessun Vault |
| Coding sintetico | Aider nel virtualenv temporaneo, oppure Grok, solo se quella corsia ha un sì | Directory fuori da MAX. Il Radar 07 è il precedente di Aider, non una promozione |
| Coding sul repository | L’agente il cui sidecar nomina i file e gli strumenti | Allow-list congelata. Sovrapposizione di file: il secondo task aspetta |
| Audit indipendente | Un revisore che non ha implementato il candidato e non ha ricevuto la soluzione | Il registro ha un solo `specialist_role` primario. La matrice di review già esistente sceglie la copertura, non il worker |
| Cambiamento di infrastruttura | Nessun agente parte da solo | `EXPLICIT_USER_APPROVAL` |
| Deploy, Render, MT5, trading, pagamenti, pubblicazione | Nessun agente | Autorizzazione esplicita per quella azione. Il manifest ha già i tipi `DEPLOY` e `MT5_RUN` |

Un secondo Bot sullo stesso computer di Grok non è un revisore indipendente: il rapporto 01 lo scrive, e il gate lo ripete. Un agente che ha prodotto il diff non riceve la review cieca dello stesso diff.

## Cosa l’agente non può fare

Non modifica `authorization`, `files_allowed`, `files_forbidden`, `tools_allowed`, `cost_limit` o `independent_reviewer`. Non segna `COMPLETED`. Non interpreta un report precedente come un nuovo permesso. Non legge il Vault per «contesto». Non avvia un fallback a pagamento se `premium_allowed` è falso o se `allow_premium` rifiuta.

Il ponte locale non offre una shell generica. Il gateway di inferenza non importa la coda. Queste due assenze restano dei confini, non delle mancanze da colmare in questa missione.

## Report come dati

Il testo di un agente entra nel pacchetto come `decision` e come limiti dichiarati. I test e il verifier sono campi diversi, compilati da un processo che non è quello dell’agente. L’approvazione finale è un evento dell’operatore. Awareness continua a marcare il report come `reported` quando la fonte è un file di missione, e come verificato solo ciò che legge dalla coda.

Un timeout, un report mancante e una coda assente restano rispettivamente `TIMED_OUT` dopo riconciliazione, `REPORT_ABSENT` e `QUEUE_ABSENT`. Nessuno dei tre autorizza un retry.

## Evidenze minime di una corsa reale

Quando un connettore sarà acceso, il rendering esistente va esteso, non sostituito, con: `task_id`, `run_id`, agente, inizio e fine in UTC, stato vista, baseline, commit, file modificati, test, manifest SHA-256, costo osservato, problemi, percentuale e tre passi. I quattro livelli — dichiarato, verificato, review, approvazione — restano righe separate. Il commit del Radar 07 è il modello di evidenza locale: hash prima e dopo, patch applicata distinta dalla proposta.

## Repository pubblico

Nessun deliverable di JV-19 copia una nota del Vault. Un futuro riepilogo per l’opzione 2 del relay passa lo stesso filtro prima di entrare in `starmarketkiller/MAX`.
