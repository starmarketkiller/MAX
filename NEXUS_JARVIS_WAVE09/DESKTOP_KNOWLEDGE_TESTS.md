# Test della vista

14 novembre 2026. `python -m pytest server/tests/test_jv_wave09_desktop.py server/tests/test_jv_wave08_pilot.py -q --basetemp .pytest-wave09`: 16 passed.

| Caso | Esito |
|---|---|
| Domanda sulle fonti autorizzate | `HISTORICAL`, citazione con hash della fonte A, non presentata come stato di oggi |
| Cinque domande | Livelli dimostrati e sconosciuti separati, citazioni A, B e D |
| Indice assente | `UNKNOWN` |
| Quinto documento e Vault | `DENIED`, nessuna lettura |
| Dato `STALE` | Etichetta di non aggiornato, `current` falso |
| Contraddizione | `resolved` falso |
| Cronologia | Il messaggio locale resta dopo il cambio pagina. Un file sentinella non cambia |
| Chiusura | `history_written` falso |
| Finestra Tk | Creata, ritirata, usata e distrutta. Titolo «Jarvis candidato» |
| Modello | I sorgenti nuovi non nominano la porta del gateway, non aprono URL e non importano la sessione del client |

Il test Tk dimostra che la finestra candidata funziona su questo computer. Non è il collaudo umano del client attivo.
