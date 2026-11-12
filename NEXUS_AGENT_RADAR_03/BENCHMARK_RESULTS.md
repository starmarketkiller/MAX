# Risultati del benchmark

Le prove sono T1, T2 e T3 definite in `NEXUS_AGENT_RADAR_01/NEXUS_BENCHMARK_PLAN.md`. Stasera non è stata lanciata nessuna chiamata. Le righe Ministral sono il risultato già scritto in `1a7076f`, non una nuova misura. `PARTIAL` significa che il testo è arrivato ma non soddisfa tutti i criteri di PASS. Non è stato promosso a PASS e non è stato segnato FAIL.

| Corsia | T1 | T2 | T3 | Secondi | Token | Costo | Retry | Intervento | Note |
|---|---|---|---|---|---|---|---|---|---|
| Ministral `ministral-3:3b` | PARTIAL | PARTIAL | PASS | 69,80 / 23,64 / 8,83 | tetto 180 / 120 / 220 | 0 | 0 | 0 | misura di `1a7076f`, non ripetuta |
| Grok Linux | NOT_RUN | NOT_RUN | NOT_RUN | — | — | — | — | — | nessun output di ricognizione |
| OpenRouter `cohere/north-mini-code:free` | NOT_RUN | NOT_RUN | NOT_RUN | — | — | prezzo di listino 0, chiamata non fatta | — | — | chiave assente |
| Groq `openai/gpt-oss-20b` | NOT_RUN | NOT_RUN | NOT_RUN | — | — | listino non usato | — | — | chiave assente; quota Free non letta |
| Gemini | NOT_RUN | NOT_RUN | NOT_RUN | — | — | — | — | — | non autorizzato; escluso da Jarvis |
| Aider | NOT_RUN | NOT_RUN | NOT_RUN | — | — | — | — | — | selezionato, non installato |

Nessun test nuovo è stato eseguito stasera. L’unico PASS della tabella è il T3 di Ministral del pomeriggio: il file temporaneo, eseguito dal benchmark e non dal modello, risultava verde. T1 e T2 di quel run restano parziali perché il tetto di token ha tagliato la risposta.

Nessuna riga è FAIL. Un FAIL richiederebbe una chiamata completata che non rispetta il criterio. Qui le chiamate nuove non sono partite.
