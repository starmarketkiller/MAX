# JV-34 — Streaming e cancellazione

Il candidato vive in `server/jarvis_v1/performance/temp_stream_gateway.py` e parla solo su `127.0.0.1:8766`. Il file caricato dal PID 7532 non è stato modificato.

## Trasporto

`POST /v1/jarvis/chat` con `stream: true` scrive NDJSON. Ogni pezzo è `{"token","done":false}`. La chiusura normale è `{"done":true,"state":"COMPLETED","partial":false,"reply"}`. Senza `stream`, la risposta è il JSON completo `{"ok":true,"output":{"reply"},"channel","state":"COMPLETED"}`.

Il canale `desktop` seleziona il prompt Jarvis e, a risposta completa, `guard_desktop_reply`. Un canale assente resta il prompt telegram. Nel collaudo i due campi sono tornati `desktop` e `telegram`.

Senza `Authorization` la risposta è HTTP 401 e la generazione non parte. Il log del processo temporaneo non contiene il token, né `Authorization`, né `Bearer`.

## Storia e duplicati

`settle_turn` registra il testo interrotto con `partial: true` e `state: CANCELLED`. Quel turno non entra nell'insieme delle risposte completate. Il completamento dello stesso `request_id` viene accettato una volta. Un secondo completamento torna `duplicate_ignored` e non aggiunge un'altra riga.

La finestra di questo worktree mostra il prefisso `[interrotta]` quando `partial` è vero. Il pulsante chiama `close_active_request`. Se il lettore ha registrato il socket, la chiusura avviene da quel pulsante. Il percorso visibile sulla porta 8765 resta `session.send`, perché quel gateway consegna ancora il corpo intero. Lo streaming della finestra si accende solo con `JARVIS_STREAM_GATEWAY=8766`.

## Cancellazione

Alla disconnessione del client, o allo scadere di `deadline_s`, il ciclo smette di leggere e chiama `HTTPConnection.close()`. Il log registra `upstream_close_requested` con i secondi di quella chiamata.

Misure del 13 novembre 2026, Europe/Rome, modello `ministral-3:3b` già residente:

| Prova | Primo byte | Totale | Esito |
|---|---:|---:|---|
| Senza streaming, canale telegram, prima chiamata | 32479 ms | 32479 ms | `ok`, stato COMPLETED |
| Streaming desktop, `Di' solo: pronto` | 17173 ms | 17817 ms | token `P`, `ronto`, `.`, poi COMPLETED `Pronto.` |
| Senza streaming, stessa frase desktop, chiamata successiva | 1009 ms | 1009 ms | JSON completo `Pronto.` |
| Client chiuso dopo il primo byte del corpo | 1969 ms | chiusura client 1970 ms | `done: true` assente |
| Richiesta breve subito dopo l'interruzione | — | 6079 ms | HTTP 200, `ok` |
| `deadline_s` 0,05 su un elenco lungo | — | 1742 ms | HTTP 504, `drained: false`, `upstream_closed: true`, stato CANCELLED |

`close()` è tornato in 0,000171 s nel caso del client e in 0,000173 s nel caso del deadline. Il processo temporaneo 20168 è stato terminato. La porta 8766 non è rimasta in ascolto. I PID 7532 e 8824 erano gli stessi prima e dopo.

## Che cosa è dimostrato su Ollama

Il socket verso Ollama è stato chiuso e la risposta HTTP non ha atteso l'elenco lungo: il deadline è uscito in 1742 ms con `drained: false`. La richiesta successiva è stata servita in 6079 ms. Questo tempo è troppo lungo per dichiarare che il campionamento si sia fermato al momento della chiusura. La prova registra il flusso chiuso e il processo Ollama ancora in ascolto, con lo stesso PID 8824. Non registra l'arresto del sampler.

## Attivazione, non eseguita

Sostituire il PID 7532 richiede un sì separato. Fino ad allora la finestra in uso non mostra i token. I passi, il rollback e l'identità dei processi sono in `APPROVAL_GATES.md`.
