# Accettazione desktop

13 novembre 2026, Europe/Rome. Verdetto: `USER_ACCEPTANCE_PENDING`. Non è `PASS`.

## Prova del proprietario

È stata osservata una risposta completa nella finestra. Vale solo per quel fatto. Non dimostra lo streaming progressivo, l'annullamento volontario né l'etichetta di timeout.

## Processo

| Controllo | Esito |
|---|---|
| Client | `pythonw.exe` PID 7140, avviato alle 23:13:20, da `MAX-wave01\server\jarvis_v1\desktop\__main__.py` |
| Launcher | PID 21600, avviato alle 23:13:19 |
| Commit del worktree | `e6c2a62`, 17:41:10. Il processo è partito dopo quel commit |
| Gateway | PID 1504, porta 8765, avviato alle 17:37:10. Non è stato modificato in questa wave |
| Ollama | PID 8824 |

Il percorso del processo conferma il worktree. Non sostituisce il collaudo dei comportamenti mancanti.

## Criteri

| # | Criterio | Esito |
|---|---|---|
| 1 | Client dal worktree corretto | Verificato sul processo, non sul comportamento |
| 2 | Streaming progressivo | Non osservato |
| 3 | Risposta completata | Osservata dal proprietario |
| 4 | Annullamento volontario | Non osservato |
| 5 | Etichetta di timeout distinta | Non osservata |
| 6 | Identità Jarvis | Non ridimostrata in questo collaudo |
| 7 | Cronologia | Non ridimostrata in questo collaudo |

La percentuale V1 non sale. I criteri originali danno un punto solo a una prova ripetibile nel perimetro giusto. Chat e finestra sono già contate. La frase di identità sulla finestra nuova non è stata riportata.
