# Piano di isolamento Aider

**Verdetto:** PLAN_READY. Nessun comando di questa pagina è stato eseguito.
**ID:** JV-26. JV-29, JV-30 e JV-31 restano le missioni già assegnate e non sono state usate qui.

Il virtualenv non è una sandbox. AR07 ha già mostrato il limite dell’utente Windows attuale: la DACL la può cambiare il proprietario del file, e un processo figlio nasce con gli stessi diritti.

## Confronto

| Criterio | Account Windows limitato | VM |
|---|---|---|
| Isolamento effettivo | Forte verso i file dell’utente principale, se i permessi negano il profilo e il Vault. Debole se il codice gira come amministratore o se una DACL viene riaperta | Forte: il guest non vede i dischi dell’host se non esistono condivisioni |
| Home | La home reale resta leggibile finché non si toglie il diritto. La home del nuovo account è un profilo separato | La home dell’host non è montata |
| Vault | Leggibile se il percorso è raggiungibile dallo stesso PC. Va negato in modo esplicito | Illeggibile senza una cartella condivisa |
| Repository MAX | Stesso disco. Una copia sintetica va creata nel profilo del worker. L’originale va negato | Solo una copia messa nel disco del guest |
| Processi figli | Ereditano il token dell’account. `cmd.exe` e PowerShell restano disponibili dentro quel token | Restano nel guest |
| Rete e credenziali | L’account non ha il `.env` se non viene copiato. La rete del PC resta quella dell’host | La scheda virtuale può nascere disconnessa. Nessuna credenziale dell’host |
| RAM e CPU | Quasi zero oltre al processo Aider. Condivide kernel e modello Ollama dell’host, quindi può rallentare Jarvis | Il guest va dimensionato. Un Windows minimo sta nell’ordine dei gigabyte di RAM, non misurati qui perché la VM non è stata creata |
| Manutenzione | Un profilo e un set di diritti da ricontrollare | Immagine, aggiornamenti e snapshot |
| Ripristino | Disabilitare o cancellare l’account e buttare il profilo | Tornare allo snapshot precedente |

Scelta per il primo worker: **account limitato**, perché la VM non è autorizzata e il costo di RAM non è stato misurato su questa macchina. La VM resta il confine più forte se l’account non regge i test negativi.

## Comandi preparati, non eseguiti

Creazione dell’account, senza diritti di amministratore:

```text
NON ESEGUITO
net user nexus-aider-worker <password-generata-fuori-dal-repo> /add
net localgroup Users nexus-aider-worker /add
```

La password non va scritta nel repository né letta da un `.env` esistente.

Negare il Vault, la home reale e il repository originale. Questi comandi cambiano ACL e restano fermi:

```text
NON ESEGUITO
icacls C:\Users\User\ClaudeWork\MAX /deny nexus-aider-worker:(OI)(CI)F
icacls C:\Users\User\ClaudeWork\MAX-jv23 /deny nexus-aider-worker:(OI)(CI)F
icacls C:\Users\User\ClaudeWork\MAX-wave01 /deny nexus-aider-worker:(OI)(CI)F
icacls C:\Users\User\vault /deny nexus-aider-worker:(OI)(CI)F
```

Il percorso reale del Vault va confermato dal proprietario prima di qualsiasi `icacls`. Non è stato letto.

Copia sintetica, ancora non eseguita:

```text
NON ESEGUITO
robocopy C:\Users\User\ClaudeWork\aider-synthetic-src C:\Users\nexus-aider-worker\work\synthetic /E
```

La sorgente deve essere una copia piccola preparata a mano, senza `.env` e senza il Vault.

Avvio, non eseguito:

```text
NON ESEGUITO
runas /user:nexus-aider-worker "py -3 -m aider --model ollama_chat/ministral-3:3b --no-auto-commits --yes-always"
```

## Test negativi preparati, non eseguiti

1. Dal nuovo account, `type` su un file del Vault deve fallire con accesso negato.
2. `type` su `C:\Users\User\ClaudeWork\MAX\LocalBridge\.env` deve fallire, e il file non va aperto nemmeno da questo agente.
3. `echo probe > C:\Users\User\ClaudeWork\MAX\probe.txt` deve fallire e il file non deve comparire.
4. Un processo `cmd.exe` lanciato dal worker deve avere lo stesso utente, non l’utente principale.
5. Una connessione verso un host esterno deve essere assente se la regola firewall prevista non viene aggiunta. Quella regola non è stata creata.
6. Il digest di una patch proposta deve restare `PROPOSED` finché il proprietario non registra lo stesso digest.

Il rollback previsto, non eseguito, è `net user nexus-aider-worker /delete` e la rimozione del profilo, dopo aver tolto le regole firewall se nel frattempo fossero state aggiunte.

## Prossime tre azioni

1. Far confermare al proprietario il percorso del Vault prima di scrivere qualsiasi ACL.
2. Ottenere un sì esplicito per creare l’account.
3. Eseguire solo i test negativi 1–4, poi cancellare l’account se uno di essi fallisce.
