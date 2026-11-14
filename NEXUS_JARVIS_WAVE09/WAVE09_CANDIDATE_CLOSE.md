# Chiusura del candidato 368be58

14 novembre 2026, 18:24 Europe/Rome. Worktree `C:\Users\User\ClaudeWork\MAX-wave09-check`. Il Jarvis in uso resta su `MAX-wave01`, commit `47dde63`. Non è stato integrato nulla e il gateway non è stato toccato. La prontezza resta **3/10**.

| Verdetto | Esito |
|---|---|
| Salvataggio Markdown, collaudo manuale | `PASS` |
| Timeout isolato | `PASS` |
| Recupero della chat dopo il timeout | `PASS` |
| Scarto della risposta tardiva | `PASS` |
| Regressione sull'annullamento | `PASS` |
| Integrazione nel client principale | `IN_ATTESA` |

## Salvataggio manuale

Hai chiesto il salvataggio, hai aperto il file in Esplora file e hai verificato il testo. La rilettura del file nel worktree isolato conferma lo stesso contenuto:

`C:\Users\User\ClaudeWork\MAX-wave09-check\NEXUS_JARVIS_WAVE09\candidate-home\saved-replies\risposta-deb835083a2d4ea9a837f5c329340885.md`

```
# Risposta Jarvis

Risposta di prova, senza modello.
```

La cronologia del candidato registra prima la risposta completata, poi la frase di salvataggio, e solo dopo il percorso. Il percorso coincide con il file aperto.

## Otto test rieseguiti

Comando, senza contatto al gateway: `python -m pytest` sui test sotto. Risultato: **8 passed**.

| Test | Prova |
|---|---|
| `test_deadline_times_out_and_a_late_reply_cannot_enter` | Timeout `DEADLINE`. Il testo tardivo non entra. Un deposito successivo è `duplicate_ignored`. La risposta dopo è «seconda pronta» |
| `test_window_shows_timeout_then_accepts_the_next_message` | La finestra mostra «tempo scaduto». Invia torna disponibile. Il messaggio successivo compare. Il salvataggio scrive la risposta nuova |
| `test_markdown_save_writes_then_reports_the_path` | Il percorso è restituito solo dopo la scrittura. Senza una risposta non crea file |
| `test_write_error_is_visible_and_existing_file_is_kept` | L'errore è visibile e senza percorso. Il file esistente resta com'era |
| `test_partial_turn_is_not_a_completed_reply_and_duplicate_is_ignored` | Un annullamento resta parziale. Il duplicato di una risposta completa è ignorato |
| `test_stream_session_keeps_cancel_distinct_from_a_full_reply` | `USER_CANCEL` non diventa una risposta completa |
| `test_stream_diag_keeps_the_cause_and_drops_the_reply` | La diagnosi di timeout conserva `DEADLINE` e non il testo della risposta |
| `test_cancel_discards_a_late_reply` | Nel percorso non in streaming, la risposta arrivata dopo l'annullamento non entra in chat |

## Cosa serve per il client principale

Il client in uso non contiene questo salvataggio né il sigillo del timeout. Per portarli lì serve un sì esplicito. L'integrazione copierebbe, nel desktop di `MAX-wave01`, solo:

- la frase «Salva questa risposta in un file Markdown»;
- la scrittura in `saved-replies`, con percorso mostrato dopo il file e senza sovrascrittura;
- la chiusura `TIMEOUT` / `DEADLINE` che scarta la risposta tardiva.

Non include il gateway, il profilo live e la cronologia già aperta. Dopo il sì, il Jarvis attuale va riaperto da te: non va sostituito mentre lo stai usando. Fino a quel collaudo sulla finestra principale la prontezza resta 3/10.
