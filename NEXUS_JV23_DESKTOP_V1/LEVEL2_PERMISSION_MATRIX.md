# Permessi di livello 2

Il livello confermato è 2. Senza verifica `CONFIRMED` il codice resta a 1 e blocca le scritture. Il livello 2 non esegue nulla da solo: ogni azione della prima tabella richiede `explicit=True` nel codice. La chat non può impostare quel flag.

| Azione | Con autorizzazione esplicita | Senza |
|---|---|---|
| Creare o modificare un promemoria nel file locale | Consentita. Nessun toast di Windows | Rifiutata |
| Organizzare un testo fornito nella chiamata | Consentita, file sotto `notes` | Rifiutata |
| Aggiornare una delle quattro categorie | Consentita | Rifiutata |
| Preparare una task sintetica come file JSON | Consentita. `submitted=false`. Il dispatcher non parte | Rifiutata |
| Leggere lo stato dei progetti | Consentita anche durante lo stop | — |
| Aprire uno dei quattro pannelli | Consentita | Rifiutata |
| Leggere un `.txt` o `.md` dentro `inbox` | Consentita | Un percorso fuori da `inbox` è rifiutato |

Sempre rifiutate, anche con richiesta esplicita e livello 2: push, merge, deploy, email, messaggi, pagamenti, eliminazioni importanti, installazioni, modifiche a Windows, credenziali, dati personali non autorizzati, provider cloud, agenti reali, trading, MT5, avvio del dispatcher, lettura del Vault.

Lo stop di emergenza rifiuta le azioni nuove e gli invii. La lettura dello stato resta disponibile. Lo stop non comanda processi esterni.
