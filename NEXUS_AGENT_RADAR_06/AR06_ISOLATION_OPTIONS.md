# Opzioni di isolamento

Nessuna di queste opzioni è stata attivata. Il virtualenv del Radar 05 isola i pacchetti Python. Non isola i file, la rete né i comandi.

## Cosa è successo con l’utente corrente

Aider 0.86.2, avviato con `--no-analytics`, ha creato `%USERPROFILE%\.aider`: `analytics.json` con una uuid, `installs.json` con il percorso del virtualenv, e una cache dei prezzi da circa 4 MB. Ha anche scritto `Your Name` nel config Git locale dei repository temporanei. Il config del repository MAX non è stato riscritto. Il processo poteva comunque leggere il Vault, perché il token Windows è lo stesso.

`Path.home()` di Python, su Windows, segue `USERPROFILE`. Spostare `USERPROFILE` e `HOME` solo nel processo figlio manderebbe quella scrittura nel home temporaneo, se Aider non usa un percorso assoluto già calcolato. Non impedisce a un comando di aprire `C:\Users\User\ClaudeWork\MAX\vault`. È un dirottamento delle scritture educate, non un confine.

## Opzioni, dalla più debole

| Opzione | File Windows | Scritture nel profilo | Cache e analytics | Rete | Comandi | Adatta al materiale NEXUS |
|---|---|---|---|---|---|---|
| Virtualenv e directory temporanea | stesso utente | osservate nel Radar 05 | osservate | aperta, Ollama in locale e download della cache | stessi dell’utente | no |
| Stesse cose, con `USERPROFILE` del processo puntato a un home temporaneo | stesso utente, lettura ancora possibile | dirottate se il codice usa `Path.home()` | nel home temporaneo | ancora aperta | ancora possibili | no |
| Utente Windows separato, senza ACL su MAX, Vault e `.env` | negate dall’ACL | profilo di quell’utente | nel suo profilo | ancora aperta salvo un’altra regola | solo i diritti di quell’utente | possibile dopo una prova dell’ACL |
| Sandbox di Windows o una VM spenta verso i dischi del PC | disco separato | profilo separato | nel disco separato | filtrabile dalla VM | dentro la VM | è il confine da avere prima del materiale NEXUS |

L’utente separato e la VM non si creano in questa missione. Crearli è una modifica del sistema e richiede un sì diverso dall’installazione di Aider.

## Rete e comandi

Ollama ascolta su `127.0.0.1:11434`. Questo basta all’inferenza. Il download della cache prezzi non è inferenza: è rete in uscita. Per le fixture sintetiche si può registrare e accettare. Per il materiale NEXUS la rete in uscita del processo va chiusa, oppure il materiale non entra nel processo.

I comandi di Aider passano da una conferma. Nel codice letto nel Radar 05 la conferma di una shell richiede un yes esplicito, mentre altre conferme accettano il default Yes, e un EOF vale come default. Il runner del secondo pilota non deve chiudere stdin con un EOF e non deve rispondere Yes. Anche così, un comando confermato per errore gira con il token del processo. Per questo i figli diversi da Python e da `git` sono una violazione.

## Decisione

Le prove sintetiche del piano possono usare l’utente corrente, il home di processo dirottato e l’elenco di file. Non sono una sandbox. Prima di passare un file di NEXUS, serve l’utente separato o una VM, con un controllo che quell’identità non legga il Vault. Fino a quel controllo il secondo pilota resta sulle fixture.
