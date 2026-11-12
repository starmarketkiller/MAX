# Architettura di collegamento

Jarvis resta sul PC Windows. Grok Bot, se la ricognizione riesce, resta sul suo computer cloud. GitHub MAX è il repository pubblico. Il Vault NEXUS non viene collegato. L'autorità di firma non è Grok. Il Control Center non riceve un endpoint. Nessun tunnel e nessun ordine MT5 escono da questa proposta.

| Opzione | Autenticazione | Autorizzazione | Isolamento | Audit | Costo | Errori | Segreti |
|---|---|---|---|---|---|---|---|
| Scambio di file e manifest | Nessuna. Si copiano a mano i file del pacchetto | L'operatore sceglie i file | Alto: niente rete nuova | Il rapporto elenca i percorsi | €0 | Un file mancante si ripete | Il pacchetto non contiene segreti |
| GitHub con permesso di lettura | Clone pubblico, senza token | Nessun write, nessun collaboratore nuovo | Il clone sta in `/workspace/reviews` ed esclude `vault/` | Il commit SHA nel rapporto | €0 oltre il piano già in uso | Clone fallito: stop | Nessun token nel prompt |
| API autenticata | Token o OAuth | Scope da definire | Richiede un servizio | Dipende dal servizio | Non verificato | Rete e scadenza del token | Il token non deve stare sul computer condiviso |
| Coda di task | Identità del membro | La coda attuale non è esposta a Grok | Basso finché la coda è sul PC | Ledger locale | €0 se resta locale | La coda non è un trasporto verso Grok | Non si mette la coda sul computer remoto |

La via minima è la prima, e per il codice pubblico la seconda senza token. L'API autenticata e la coda restano fuori finché non c'è un custode e un permesso di scrittura deciso a parte.

Grok non invia ordini MT5, non modifica il gateway, non tocca Render e non apre il Control Center. L'esecuzione sul PC Windows resta Never allow, così un Bot non legge `LocalBridge/.env` né il Vault.
