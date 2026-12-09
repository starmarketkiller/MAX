# Diagnosi dell'interruzione spontanea

Verifica del 13 novembre 2026, Europe/Rome. Il gateway in ascolto non è stato riavviato.

## Stato osservato prima della patch

| Controllo | Risultato |
|---|---|
| Branch di partenza | `cursor/jv-wave04-1242`, commit `f002096` |
| Gateway | `127.0.0.1:8765`, PID 19680, `python -m jarvis_v1.performance.temp_stream_gateway` |
| Health | `ok=true`, `ollama_reachable=true`, `port=8765` |
| Ollama | PID 8824, porta 11434 |
| Finestre desktop | Due processi già aperti da `MAX-wave01`. Non sono stati chiusi. |

Il codice caricato dal PID 19680 è quello precedente a questa wave. Modificare i file non cambia quel processo.

## Perché compare `[interrotta]`

La finestra aggiungeva `[interrotta]` a ogni voce di cronologia con `partial: true`. Quel flag nasce solo dal percorso `CANCELLED` di `settle_turn`.

Il gateway candidato, nella versione in esecuzione, tratta la scadenza come un annullamento:

- il desktop invia `deadline_s` 90;
- `StreamTrial.handle` considerava scaduto il tempo con la stessa funzione usata per l'annullamento;
- alla scadenza chiudeva il socket verso Ollama;
- la riga finale del flusso diceva `state: CANCELLED` e `partial: true`.

La finestra non distingue, in quel processo, una scadenza da un clic su `Interrompi l'attesa`. L'utente può quindi vedere `[interrotta]` senza avere premuto il pulsante. Novanta secondi sono compatibili con una risposta di `ministral-3:3b` che continua a produrre token.

## Le otto verifiche

1. **Timeout della finestra.** Il thread della finestra non ha un timer che chiama `cancel`. Il pulsante e lo stop di emergenza sono gli unici ingressi locali. Il tick aggiorna solo il testo di attesa.
2. **Timeout HTTP.** `read_ndjson` usa un timeout di socket di 90 secondi per ogni lettura, e manda lo stesso valore come `deadline_s`. Sono due scadenze diverse: silenzio del socket e durata totale lato gateway.
3. **Chiusura del socket.** La chiusura locale avviene in `close_active_request`. La chiusura a monte, nel processo attuale, avviene anche quando scade `deadline_s`.
4. **Parser.** Un JSON incompleto finiva nello stesso ramo delle altre eccezioni di rete. Nella patch ha causa `PARSE_ERROR`.
5. **Stati.** `CANCELLED` è una richiesta dell'utente o un socket chiuso dal client. `TIMEOUT` è una scadenza o uno stallo. `ERROR` è un parser o una risposta vuota. `COMPLETED` è la riga finale `MODEL_DONE`. Un `CANCELLED` arrivato senza richiesta locale diventa `UNREQUESTED_CANCEL`.
6. **Ollama.** Il candidato registra `UPSTREAM_STALL` se la lettura verso `127.0.0.1:11434` scade, e `PARSE_ERROR` se una riga non è JSON. Il processo 19680 non ha ancora questo codice.
7. **Thread della finestra.** Il worker è un daemon. Se la finestra è già chiusa, `root.after` viene ignorato. Questo non marca la risposta come interrotta.
8. **Correlazione.** Ogni invio ha un `request_id`. Il candidato scrive `stream_diag.jsonl` con stato, causa, durata, numero di token e classe di errore. Non scrive la domanda né la risposta.

## Patch candidata, non attivata sul PID 19680

- `end_state` separa completamento, timeout, errore e annullamento.
- La scadenza non è più la stessa condizione dell'annullamento utente.
- La finestra mostra `[interrotta]` solo per `USER_CANCEL`, `[tempo scaduto: DEADLINE]` per un timeout e `[chiusura: UNREQUESTED_CANCEL]` quando il gateway chiude senza una richiesta locale.
- `deadline_s` resta 90, così il processo già in esecuzione non riceve una scadenza diversa. Allungarla, o caricare questa patch nel processo, richiede un'approvazione.

## Prova

`server/tests/test_jv_wave05.py`: flusso completato, timeout con causa, annullamento manuale, `CANCELLED` non richiesto, errore di parser, scadenza che non chiude un flusso sintetico ancora aperto. Insieme alle suite delle wave 02, 03, 04 e all'identità JV-24R: 41 test passati. Il processo 8765 non è stato sostituito, quindi la prova di un flusso lungo sul gateway vivo resta aperta.
