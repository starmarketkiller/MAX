# Timeout e salvataggio

14 novembre 2026, Europe/Rome. Worktree isolato `C:\Users\User\ClaudeWork\MAX-wave09-check`, branch `cursor/jv-wave09-timeout-save-1242`. Il Jarvis già aperto resta su `MAX-wave01` e non è stato modificato. Il gateway non è stato riavviato né interrogato da questi test.

La prontezza ufficiale resta **3/10**. Il timeout qui è simulato: non è il collaudo sulla finestra in uso.

## Cosa può fare la finestra in uso

La chat non ha un comando di salvataggio. Le due frasi del modello non corrispondono a un'azione collegata.

| Azione nel codice | Cosa scrive | Dalla chat |
|---|---|---|
| `organize_provided_notes` | Un `.txt` con nome casuale in `notes`, solo con autorizzazione esplicita di livello 2 | No |
| `prepare_synthetic_task` | Un `.json` in `synthetic-tasks`, senza inviarlo | No |
| Pulsante «Salva» del profilo | Solo la categoria del profilo | No, è un pulsante |

Nessuna delle due scrive Markdown né mostra un percorso dopo una frase in chat.

## Timeout isolato

`PASS` nel client isolato.

Una risposta simulata che resta oltre 0,15 secondi chiude il turno con `TIMEOUT` / `DEADLINE`. Il testo visibile contiene «tempo scaduto». «Invia» torna disponibile. Il messaggio successivo riceve «seconda pronta». La risposta tardiva `NON DEVE COMPARIRE` non entra nella cronologia e un `commit_turn` successivo sullo stesso id è `duplicate_ignored`.

L'annullamento volontario resta distinto: una risposta tardiva dopo `USER_CANCEL` può ancora essere archiviata, come già previsto dai test precedenti. Il sigillo nuovo vale per il timeout.

## Salvataggio isolato

`PASS` nel client isolato.

La frase esatta «Salva questa risposta in un file Markdown» salva l'ultima risposta completata. Il percorso compare solo dopo la scrittura. Un errore di scrittura resta senza percorso. Un file già presente non viene sovrascritto.

File di prova:

`C:\Users\User\ClaudeWork\MAX-wave09-check\NEXUS_JARVIS_WAVE09\save_trial\saved-replies\risposta-ad057d6262e04023a4f3ba2c2215f0fc.md`

Contenuto verificato: la risposta «Risposta di prova, senza modello.»

## Test

`python -m pytest server/tests/test_jv_wave09_timeout_save.py` più i tre test di annullamento e diagnosi già esistenti: 8 passed. Nessuna richiesta al gateway.

## Come ripeterlo sul PC

1. Lascia aperta la finestra Jarvis che stai usando.
2. In un terminale:

```powershell
cd C:\Users\User\ClaudeWork\MAX-wave09-check
$env:PYTHONPATH = "C:\Users\User\ClaudeWork\MAX-wave09-check\server"
python -m jarvis_v1.desktop.isolated_trial
```

3. Si apre «Jarvis isolato — collaudo». Non usa il gateway e scrive solo in `NEXUS_JARVIS_WAVE09\candidate-home`.
4. Scrivi `ciao` e premi Invia. Compare «Risposta di prova, senza modello.»
5. Scrivi `Salva questa risposta in un file Markdown` e premi Invia. Il percorso compare sotto `candidate-home\saved-replies`. Aprilo e confronta il testo.
6. Scrivi `risposta lenta` e premi Invia. Compare il tempo scaduto e Invia si riattiva. Scrivi di nuovo `ciao`. La frase `QUESTA NON DEVE ENTRARE` non deve apparire.
