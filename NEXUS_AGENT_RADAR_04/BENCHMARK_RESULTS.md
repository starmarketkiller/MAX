# Risultati

Aider non è stato installato e le tre prove non sono state lanciate. `NOT_RUN` non è un FAIL.

| Prova | Aider + `ministral-3:3b` | Ministral senza Aider, da `1a7076f` |
|---|---|---|
| T1 | NOT_RUN | PARTIAL, 69,80 s |
| T2 | NOT_RUN | PARTIAL, 23,64 s |
| T3 | NOT_RUN | PASS, 8,83 s, assert eseguito dal benchmark |

Durata, test, diff, tentativi e token di Aider: assenti. Costo API di questa missione: 0. Interventi manuali: 0, perché il comando non è partito.

La colonna di destra misura il modello chiamato da uno script, con un tetto di token. Non misura Aider. La pagina LLM di Aider avverte che un modello debole può rispondere in codice e comunque non farsi applicare la modifica. Quel caso, se arriverà, si segnerà sulla riga di Aider e non riscrive il PASS di T3 del pomeriggio.
