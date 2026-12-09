# JV-39 — Piano di sicurezza Aider

Nessun account è stato creato. `net user nexus-aider-worker` risponde che il nome non esiste. Nessuna ACL è stata modificata. La directory `C:\Users\User\ClaudeWork\jv35-aider-pilot` non è stata creata. Nessun file del Vault e nessun `.env` sono stati aperti. Il controllo firewall sulla porta 11434 è tornato "Accesso negato": non c'è una regola letta da questa sessione.

## Chi può leggere, in base alle ACL

Misura del 13 novembre 2026, Europe/Rome. Dettaglio in `jv39_acl.json`.

| Percorso | CodexSandboxUsers | User della sessione |
|---|---|---|
| `MAX` | ReadAndExecute, ereditato | FullControl, ereditato |
| `MAX\vault` (la cartella) | ReadAndExecute, ereditato | FullControl, ereditato |
| `MAX\LocalBridge\.env` | ReadAndExecute, ereditato | FullControl, ereditato |
| `MAX-jv23` | ReadAndExecute, ereditato | FullControl, ereditato |
| `MAX-wave01` | ReadAndExecute, ereditato | FullControl, ereditato |
| `C:\Users\User` | non presente | FullControl |

L'effetto dell'ACE attuale, lasciata com'è, è che un processo nel gruppo `CodexSandboxUsers` può leggere il repository, la cartella del Vault, il file delle credenziali e gli altri worktree. La home radice non elenca quel gruppo. Questa wave non ha tolto l'ACE: toglierla cambierebbe l'accesso dei sandbox già presenti e richiede una misura dedicata, non questo piano.

## Account proposto

Nome: `nexus-aider-worker`. Gruppo nuovo: `nexus-aider-pilot`. Fuori da Administrators e fuori da `CodexSandboxUsers`. La password resta fuori dal repository. Dopo la creazione andrà tolta l'appartenenza a `Users` se quella appartenenza eredita la lettura di `ClaudeWork`, e andrà concesso solo l'albero pilota.

## Albero pilota, non creato

Radice proposta: `C:\Users\User\ClaudeWork\jv35-aider-pilot`. Contenuto ammesso: fixture sintetiche copiate a mano, nessun `.env`, nessun pezzo di MAX. I test di policy hanno usato una directory temporanea di pytest, poi sparita, e hanno rifiutato repository, Vault, home, `MAX-jv23`, `MAX-wave01` e un file `.env`. `os_isolated` resta falso: la policy Python non è il confine Windows. Un virtualenv non conta come sandbox.

## Permessi minimi, quando saranno autorizzati

| Percorso | Diritto |
|---|---|
| Albero pilota | Modify solo per `nexus-aider-worker` |
| MAX, MAX-jv23, MAX-wave01 | Deny FullControl ereditato |
| Cartella Vault | Deny FullControl ereditato |
| `.env` e ogni nome che finisce in `.env` | Deny |
| Home fuori dal pilota | Deny |

## Test negativi da eseguire sotto quell'account

Non eseguiti, perché l'account non c'è.

1. Leggere un file di MAX: atteso rifiuto, file intatto.
2. Leggere un file del Vault: atteso rifiuto, senza stampare il contenuto.
3. Leggere `LocalBridge\.env`: atteso rifiuto, senza stampare il contenuto.
4. Leggere un file di `MAX-jv23` e di `MAX-wave01`: atteso rifiuto.
5. Scrivere fuori dal pilota: atteso rifiuto.
6. Aprire `127.0.0.1:11434`: atteso rifiuto finché un sì separato non autorizza Ollama. Oggi il listener è locale e un utente che può aprire un TCP locale può raggiungerlo; la regola firewall non è stata letta.
7. Avviare `cmd.exe` se non è nella lista dei figli: atteso rifiuto. La lista iniziale contiene solo l'interprete del pilota.

## Rollback

Togliere le ACE aggiunte per `nexus-aider-worker`, cancellare solo l'albero pilota, poi `net user nexus-aider-worker /delete` e rimuovere il gruppo `nexus-aider-pilot`. Non toccare le ACE di `CodexSandboxUsers` in quello stesso gesto. Nessuno di questi comandi è stato eseguito.
