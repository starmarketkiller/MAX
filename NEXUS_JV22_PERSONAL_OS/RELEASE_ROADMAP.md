# Release

Le percentuali di una release futura saranno il numero di criteri PASS diviso il numero di criteri della release. Oggi tutte e tre sono 0 PASS. Non si anticipa una percentuale di avanzamento.

## Release A — Jarvis Daily

Criteri, tutti da dimostrare senza mock:

1. Una finestra sul PC invia una frase e mostra la risposta del gateway.
2. Dopo un kill del processo, la finestra riapre e una seconda frase riesce.
3. Una domanda sullo stato risponde con lo stato della skill, incluso `QUEUE_ABSENT` se il file manca.
4. Il profilo ha solo campi confermati o esplicitamente vuoti.
5. Un promemoria sintetico compare nel ledger all’ora chiesta e non esce dal PC.
6. La notifica di quel promemoria è una riga locale.
7. Il costo API della prova è 0 euro.

Dipende dal CLI e dal gateway già misurati. Manca la finestra, lo scheduler e il file di profilo. Blocco: le decisioni 1 e 2 del rapporto. Costo previsto: tempo CPU, primo token dello stesso ordine dei 56 secondi osservati.

## Release B — Jarvis Operator

Criteri:

1. Il guard sui file è nel dispatcher e due task sullo stesso file non partono insieme.
2. L’Activity Center mostra una corsa con i quattro livelli separati.
3. Lo stop di emergenza impedisce un claim nuovo e lascia incerto ciò che era `RUNNING`.
4. Un agente compare come assegnabile solo se `integration_status` non è simulato.
5. Il riepilogo redatto esiste. Il relay nella chat ChatGPT resta spento finché un’API autorizzata non è dimostrata.
6. Una bozza di messaggio resta bozza.
7. L’iPhone, se incluso, usa un canale autenticato e non apre Ollama.

Dipende dalla Release A e da un sì sul dispatcher. Blocco: nessun agente esterno è integrato. Costo: 0 finché il worker è Ollama. Un cloud richiede tetto e sì.

## Release C — Jarvis Personal OS

Criteri:

1. I moduli B, C, F, G, H, I e J si accendono uno alla volta e restano spenti se la categoria è `REJECTED`.
2. Nessun modulo muove denaro, invia posta o comanda un dispositivo.
3. Il motore di apprendimento produce una proposta e non modifica una policy.
4. Una percentuale di progetto cita il criterio e il denominatore.
5. Il collaudo percorre Privacy Center, Activity Center e stop nella stessa sessione.

Dipende dalle release A e B e dalle categorie confermate. Costo: resta locale. Un fornitore premium è un’eccezione con `allow_premium`.
