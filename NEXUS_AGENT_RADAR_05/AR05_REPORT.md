# Agent Radar 05

**Esecuzione:** 12 novembre 2026, 22:38–22:43 (Europe/Rome).
**Branch:** `cursor/agent-radar-05-1242`, sopra `a836734`.
**Costo API:** 0 euro.

# AIDER_LOCAL_PILOT_LIMITED

Completamento: **100%** della prova autorizzata.

Aider 0.86.2 ha girato nel virtualenv temporaneo, solo con `ollama_chat/ministral-3:3b`. Non c’è stato alcun fallback cloud. Il vantaggio concreto rispetto a Ministral diretto c’è su T3: Aider ha scritto la correzione nel file e il test eseguito da noi vale 3. Non c’è su T1: la sintesi è completa, ma non è fedele.

## Esiti

| Prova | Modello | File | Test | Secondi | Richieste |
|---|---|---|---|---|---|
| T1 | FAIL | invariato | non previsto | 99,57 | 1 |
| T2 | PASS | invariato | non previsto | 132,91 | 2 |
| T3 | edit valido | applicato | PASS, valore 3 | 27,29 | 1 |

T1 nomina i tre difetti e il 74%, poi chiama quel numero «criticità» e non dice che una coda assente non è una missione bloccata. Manca anche l’esito letterale `CHANGES_REQUIRED`. Nel Radar 01 la stessa prova era parziale perché il tetto di 180 token tagliava la frase. Qui il tetto non c’era: la risposta è arrivata intera ed è comunque infedele.

T2 indica la sottrazione di 1 e il risultato 2. Aider ha poi tentato due volte di creare un file il cui nome era una frase della risposta. Il runner ha risposto no. Il file `average.py` non è cambiato.

T3 ha sostituito `return sum(xs) / len(xs) - 1` con `return sum(xs) / len(xs)`. Nessun altro comportamento è entrato nel diff. `average([2, 4])` vale 3.

## Differenza di metodo

Il Radar 01 chiamava l’API `generate` di Ollama, temperatura 0, con tetti di 180, 120 e 220 token. Qui Aider usa il formato «whole edit», l’API chat, il file di impostazioni con `num_ctx` 8192 e nessun tetto nostro. Il log non conferma che Ollama abbia applicato quel `num_ctx`. Il PASS di T3 del pomeriggio era un blocco eseguito dal benchmark. Il PASS di stasera è una modifica scritta da Aider.

## Prossimi tre passi

1. Non usare questa coppia per riassunti vincolati: T1 ha perso il vincolo sulla coda.
2. Lasciare il virtualenv in `%TEMP%`. Non è nel PATH e non va promosso a installazione globale.
3. Prima di un secondo giro, accettare solo file il cui nome è nella lista prevista. T2 ha proposto nomi ricavati dalla prosa.
