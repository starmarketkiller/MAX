# Streaming — risultati

**Verdetto:** PASS per il collaudo su `127.0.0.1:8766`. La patch non è sul gateway attivo.
**Prompt:** quello desktop del worktree, canale `desktop`. Modello `ministral-3:3b`, già residente. Nessun download e nessun cambio di configurazione Ollama.

## Tempi con il prompt desktop

Processo temporaneo PID 2872, poi chiuso.

| Modalità | Primo token o primo byte | Tempo totale | Caratteri | Esito |
|---|---|---|---|---|
| Stream, prima chiamata | 17 065 ms | 17 689 ms | 7 | 200 |
| Senza streaming, subito dopo | 909 ms | 909 ms | 7 | 200 |
| Stream a modello già usato | 286 ms | 935 ms | 7 | 200 |

Senza streaming il primo byte coincide con la fine. Con lo streaming, a caldo, il primo pezzo arriva circa 650 ms prima della frase intera. Il tempo totale non migliora: cambia solo il momento in cui compare il testo.

Una prova precedente, con un prompt corto e il modello appena sollecitato, aveva dato 28 321 ms al primo token e poi 1 510 ms senza streaming. Non va usata come confronto a regime.

## Controlli

| Controllo | Esito | Processo |
|---|---|---|
| Porta 8766 prima | Libera | — |
| Porta 8765 | PID 7532, health 200 | Invariato |
| Senza token | 401 | PID 18756 |
| Timeout 0,05 s | 504, generazione comunque letta fino in fondo | PID 18756 |
| Client chiuso al primo byte | Il server ha finito la lettura e ha scritto `client_closed_generation_drained` | PID 18756 |
| Token o header nel log | Assenti | Entrambi i giri |
| Dopo lo stop | 8766 chiusa, 8765 ancora PID 7532 | — |

Il codice di uscita 1 dei processi temporanei è quello di `kill`, non un crash durante la risposta.

## Patch

`server/jarvis_v1/performance/temp_stream_gateway.py` usa `consume_stream`. Rifiuta ogni porta diversa da 8766. Il file del gateway in `MAX-jv23` non è stato modificato. `JarvisDesktop.vbs` nemmeno.

## Test

PASS live: autenticazione, timeout con drain, interruzione client, assenza del token nel log, primo token, risposta intera.
PASS locali: `test_timeout_drains_every_chunk`, `test_unauthorized_generation_does_not_start`.

Non eseguito: mostrare i token nella finestra del proprietario. Richiede un sì per sostituire il processo sulla 8765.

## Prossime tre azioni

1. Non riavviare il PID 7532 in questo giro.
2. Autorizzare, con un sì separato, il caricamento di questo gestore al posto del gateway attuale.
3. Nella finestra, dopo quel caricamento, verificare che la prima parola compaia prima della frase completa.
