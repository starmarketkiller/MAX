# Matrice qualità e costo

I punteggi di qualità esistono solo per Ministral. Le altre righe hanno un costo documentato e una qualità `NOT_RUN`. Il listino Groq non è il costo del piano Free.

| Combinazione | Qualità vista | Costo per questa missione | Costo se si sblocca | Adatta a |
|---|---|---|---|---|
| Jarvis + `ministral-3:3b` | T1 e T2 parziali, T3 PASS | 0 | 0 | LOCAL_FAST, già in uso locale |
| Aider + Ollama, stesso modello | NOT_RUN | 0 | 0 di inferenza, più il tempo del PC | FREE_CODING_AGENT, primo candidato |
| OpenRouter `cohere/north-mini-code:free`, id singolo | NOT_RUN | 0 | 0 finché non c’è un fallback a pagamento | FREE_CLOUD, dopo l’account |
| Groq `openai/gpt-oss-20b` sul piano Free | NOT_RUN | 0 | quota Free non pubblicata nelle pagine lette; il listino Developer è 0,075 / 0,30 USD per milione | FREE_CLOUD solo dopo la lettura dei limiti dell’account |
| Groq stesso id sul piano Developer | non scelta | 0 | listino sopra, più una carta | fuori da questa missione |
| Gemini quota non pagata dentro Jarvis | NOT_RUN | 0 | i termini SEE chiedono i Servizi a pagamento per un client offerto qui | esclusa |
| Revisore premium | NOT_RUN | 0 | il piano già in uso, solo se autorizzato | PREMIUM_REVIEW |

La combinazione che si può usare oggi senza account nuovo è una sola: Ministral locale. La combinazione gratuita successiva, in ordine, è OpenRouter con l’id fissato, poi Groq se la pagina limiti dell’account mostra una quota Free per `gpt-oss-20b`, poi Aider sullo stesso Ollama. Gemini non è in questa sequenza.
