# Confronto di qualità

Il confronto usa solo prove eseguite. Un contesto largo o una posizione in classifica di utilizzo non è un punteggio.

| Corsia | T1 fedeltà | T2 difetto | T3 patch verificata | Tool osservati | Costo osservato |
|---|---|---|---|---|---|
| Ollama `ministral-3:3b` | parziale | parziale | assert verde, pytest non emesso | nessuno nella chiamata `generate` | 0 |
| OpenRouter, qualsiasi id | NOT_RUN | NOT_RUN | NOT_RUN | dichiarati dal catalogo, non osservati | non misurato |
| Gemini, qualsiasi id | NOT_RUN | NOT_RUN | NOT_RUN | documentati, non osservati | non misurato |
| Groq, qualsiasi id | NOT_RUN | NOT_RUN | NOT_RUN | documentati, non osservati | non misurato |

Nessun modello gratuito cloud è più efficiente di Ministral su questi task, perché nessuno è stato chiamato. Nessuno ha dimostrato di poter ridurre l’uso di Claude o Codex su una task complessa. L’unica corsia con un numero è quella locale, e quel numero dice che un riassunto corto e un bug di una riga sono alla sua portata, mentre una suite di test non è uscita dal modello.

Quando l’autorizzazione ci sarà, il primo id da fissare su OpenRouter per il coding è `cohere/north-mini-code:free`: è testo, ha i tool nel catalogo, contesto 256.000, completamento massimo 64.000, e Cohere sulla tabella provider non risulta in addestramento. I Nemotron gratuiti sono i più usati sulla vetrina OpenRouter di novembre 2026; la stessa tabella provider segna NVIDIA come provider che addestra sui prompt. L’uso non è la qualità, e l’addestramento li esclude dal materiale NEXUS anche sintetico finché la policy dati del piano Free non è chiarita.

Su Groq il candidato da fissare è `openai/gpt-oss-20b`: tool locale e built-in documentati, prezzo developer pubblicato, contesto 131.072. `gpt-oss-120b` costa di più a parità di finestra e non ha una prova. Su Gemini il candidato documentato per il costo è `gemini-3.5-flash-lite`, ma la clausola SEE va risolta prima di qualsiasi chiamata da questo PC.

Queste tre scelte sono l’ordine di una prova futura. Non sono un vincitore.
