# Integrazione con GitHub MAX

Repository: `https://github.com/starmarketkiller/MAX.git`.
Alle 19:00 circa del 12 novembre 2026 (Europe/Rome) l'API pubblica ha risposto `visibility=public`, `private=false`, ramo predefinito `main`.
HEAD locale di questa consegna: branch `cursor/grok-linux-01-1242`, partenza `fc6d165` sul branch JV-16. Nessun push.

## Metodo

Grok Bot può consultare il repository in due modi ufficiali, entrambi da autorizzare a mano:

1. Clone da terminale sul computer cloud, con un accesso che possa leggere un repository pubblico. Per un repository pubblico non serve un token.
2. Connettore GitHub dell'account Cursor. Il Bot agisce con i permessi dell'utente che ha autorizzato, non con un'identità macchina distinta.

Il primo contatto deve essere un clone isolato in `/workspace/reviews/`, di un solo commit, senza aprire il Vault come materiale di lavoro. Il branch di lavoro, quando servirà, nasce lì e non su `main`.

Accesso minimo per la prima prova:

- lettura del commit `fc6d165` e della documentazione già nel repository;
- nessun collaboratore nuovo;
- nessun token personale;
- nessun permesso di scrittura;
- nessun push.

Una patch si riconsegna come diff o come archivio nel rapporto. Il merge resta sul PC Windows, dopo lettura umana. I test si lanciano nel clone temporaneo e il loro esito torna nel rapporto.

## Repository pubblico

`git ls-files vault` elenca 407 percorsi tracciati, fra cui `vault/01-Trading/`. Un clone del repository pubblico riceve quei file. Questo è un fatto del repository, non una lettura del contenuto.

Per il primo test Grok non deve clonare l'intero albero. Riceve un archivio del solo commit di awareness e dei test JV-16, senza `vault/`, senza `LocalBridge/.env` e senza report di ricerca. Se in seguito si clona il repository intero, il prompt deve vietare la lettura di `vault/` e vietare qualsiasi commit che aggiunga note del Vault.

Non pubblicare dati del Vault né credenziali. Non creare un token con scope da amministrazione. Un fine-grained token, se un giorno servirà per un repository privato, avrà solo il repository MAX e solo i permessi di lettura dei contenuti, e non vivrà nel prompt.
