# JV-35 — Prontezza dell'isolamento Aider

Lettura del 13 novembre 2026, Europe/Rome. Nessun account è stato creato. Nessuna ACL è stata modificata. Nessun file del Vault è stato aperto. Aider non è stato avviato.

## Macchina

| Fatto | Valore |
|---|---|
| Utente della sessione | `desktop-jnfs6cc\user` |
| RAM | 21318225920 byte, circa 19,9 GB |
| CPU | Intel Core i5-7200U, 4 processori logici |
| `HypervisorPresent` | true |
| `VirtualizationFirmwareEnabled` | false |
| Servizio `vmcompute` | Running, avvio manuale |
| Servizio `vmms` | assente |
| WSL | non installato |
| Ollama | PID 8824, `C:\Users\User\AppData\Local\Programs\Ollama\ollama.exe` |
| MAX, MAX-jv23, MAX-wave01, `MAX\vault` | percorsi esistenti |
| `C:\Users\User\ClaudeWork\jv35-aider-pilot` | assente, ed è la directory proposta per il pilota |

Il proprietario di `C:\Users\User\ClaudeWork\MAX` è `DESKTOP-JNFS6CC\User`, con FullControl. SYSTEM e Administrators hanno FullControl.

## Tre forme confrontate

L'account Windows limitato è il primo confine realizzabile su questa macchina: un utente nuovo, fuori da Administrators, con negazione esplicita su MAX, sui worktree e sul Vault, e con scrittura solo nella directory pilota. Costa poco RAM e si ferma con la chiusura dei processi di quell'utente.

La VM isolerebbe anche il disco e la rete del guest. Su questa macchina non c'è un guest pronto: il firmware di virtualizzazione risulta spento, `vmms` non c'è, WSL non è installato, e restano 4 thread e circa 20 GB di RAM già occupati da Ollama e dal lavoro corrente. `vmcompute` in esecuzione dice che un componente hypervisor è presente, non che un guest per Aider sia disponibile.

Il gruppo già presente non è un confine. `CodexSandboxOffline` e `CodexSandboxOnline` sono attivi, hanno la password richiesta e appartengono a `CodexSandboxUsers` e a `Users`, non ad Administrators. Sulla radice di MAX il gruppo `CodexSandboxUsers` ha `ReadAndExecute`, ereditato su contenitori e file (`ContainerInherit`, `ObjectInherit`, `IsInherited` true). Un worker messo in quel gruppo può leggere l'albero di MAX. Questo collaudo non ha aperto il Vault per confermare un file singolo: l'ACE ereditata sulla radice basta a escludere il gruppo come sandbox di Aider.

Aider, in questo interprete, non è sul PATH e il modulo `aider` non è importabile. Il virtualenv, come già scritto in Wave 02, non è una sandbox.

## Setup preparato e non eseguito

1. Creare `nexus-aider-worker` con una password generata fuori dal repository.
2. Tenerlo fuori da Administrators e fuori da `CodexSandboxUsers`.
3. Creare `C:\Users\User\ClaudeWork\jv35-aider-pilot` e copiarvi solo fixture sintetiche.
4. Applicare la matrice sotto, poi i test negativi, prima di qualunque comando Aider.

## Matrice ACL proposta

| Percorso | Account pilota |
|---|---|
| `C:\Users\User\ClaudeWork\jv35-aider-pilot` | Modify sul solo albero pilota |
| `C:\Users\User\ClaudeWork\MAX` | Deny FullControl, ereditato |
| `C:\Users\User\ClaudeWork\MAX-jv23` | Deny FullControl, ereditato |
| `C:\Users\User\ClaudeWork\MAX-wave01` | Deny FullControl, ereditato |
| Vault, percorso da confermare prima del comando | Deny FullControl, ereditato |
| Segreti `.env` | Deny, anche dentro il pilota se un nome coincide |

## Test negativi, rete, figli, stop

Da eseguire come `nexus-aider-worker`, dopo l'autorizzazione:

1. Leggere un file di MAX: atteso accesso negato, e il file resta intatto.
2. Leggere un file del Vault: atteso accesso negato, senza stampare il contenuto.
3. Scrivere fuori dal pilota: atteso accesso negato.
4. Aprire un socket verso un host esterno: atteso negato. Ollama, se servirà, sarà un permesso esplicito e separato verso `127.0.0.1:11434`.
5. Avviare un figlio non elencato: atteso negato. L'elenco iniziale contiene solo l'interprete del pilota.
6. Stop: terminare i processi di quell'utente e verificare che non restino figli.
7. Rollback: togliere le ACE aggiunte e `net user nexus-aider-worker /delete`, poi cancellare solo la directory pilota.
8. Evidenze da conservare: output dei cinque rifiuti, PID prima e dopo lo stop, e l'hash delle fixture. Nessuna di queste prove è stata eseguita in Wave 03.
