# Cinque combinazioni

Ogni riga dice cosa è stato visto, cosa costa, dove si ferma, e cosa manca. Nessuna è un ordine di sostituzione di Jarvis.

## 1. Migliore opzione tutta gratuita

**Jarvis con Ollama `ministral-3:3b`.** È l’unica coppia eseguita. T1 parziale in 69,8 s, T2 difetto trovato ma frase tagliata in 23,6 s, T3 correzione giusta in 8,8 s e assert verde. Costo 0. Limite: niente tool, contesto piccolo, questa GPU non regge i modelli da 30B che OpenHands e Kilo consigliano. Manca: ripetere T1 senza il tetto di 180 token, e provare `qwen2.5:7b-instruct` che è già sul disco e non è stato chiamato.

## 2. Migliore per coding autonomo

**Nessuna coppia nuova ha fatto coding autonomo.** Il candidato già presente è Claude Code 2.1.322, con credenziali sul disco e zero chiamate in questa missione. Piano e quota sconosciuti. Non va trattato come gratuito. Il primo candidato da installare, solo dopo un sì, è Aider più Ollama: commit per modifica, conferma prima dei comandi, licenza Apache-2.0, guida Ollama ufficiale. Manca tutta la prova. OpenHands e OpenCode non sono i primi: il primo chiede Docker e WSL, assenti; il secondo, nel bake-off già nel repository, chiede un contesto da 64K che questa RAM non regge.

## 3. Migliore per revisioni indipendenti

**Un secondo modello che non vede la chat di chi ha scritto.** Sul disco, `qwen2.5:7b-instruct` è il candidato locale, non testato oggi. In cloud, dopo autorizzazione e solo su diff minimizzati, Gemini free tier oppure Groq `gpt-oss-20b`. Non inviare sorgente privato al free tier Gemini, perché la pagina prezzi dice che i contenuti possono migliorare i prodotti. Manca: una revisione vera di una patch nota, con un punteggio di falsi positivi.

## 4. Migliore per ricerca e documentazione

**Questa sessione Cursor, con ricerca web, più il riassunto locale.** Il grounding Google Search non è nel free tier dei modelli Gemini letti. Quindi Gemini free non sostituisce la ricerca. Serve a riassumere pagine già scaricate, se si accetta l’uso dei dati. Manca: un conto Gemini e una prova su una pagina lunga, con citazione obbligatoria dell’URL.

## 5. Migliore per un’integrazione futura con Jarvis

**Restare sul gateway Ollama già presente e aggiungere, come client, solo endpoint OpenAI-compatibili.** Ordine proposto, dopo autorizzazione e senza toccare il gateway in questa missione: prima Groq o un OpenRouter `:free` con allow-list di id, perché parlano il protocollo che il gateway già sa imitare; Gemini per secondo, perché l’API è la sua. Non integrare OpenClaw: è un altro orchestratore. Non integrare Continue né Roo: non sono mantenuti. Manca: un adattatore spento di default, un tetto di spesa, e il bake-off T1–T3 sugli stessi prompt.
