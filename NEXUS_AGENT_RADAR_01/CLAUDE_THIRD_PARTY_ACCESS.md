# Claude tramite altri servizi

**Data:** 12 novembre 2026 (Europe/Rome).
**Esito:** un uso gratuito e sostenibile di Claude, abbastanza grande per il lavoro NEXUS, non risulta. Le strade trovate sono un abbonamento, crediti Copilot, oppure un modello diverso.

## API ufficiale

`https://www.anthropic.com/pricing` non ha risposto in questa sessione (timeout). Il prezzo di listino dell’API Anthropic resta quindi non verificato qui. Non lo sostituisco con i prezzi Copilot. L’API ufficiale non è una quota gratuita durevole: niente in questa ricerca la descrive come tale.

## Claude già sulla macchina

Claude Code 2.1.322 è installato e ha un file di credenziali. Non ho chiamato il CLI, non ho letto il file e non conosco il piano. Può essere un abbonamento Anthropic già pagato, una sessione scaduta, o una quota residua. Finché una prova autorizzata non fa una richiesta e legge solo il contatore, lo stato è CONFIGURED, non TESTED. È la strada premium già presente, non un nuovo fornitore.

## Copilot

Copilot è una piattaforma di coding che pubblica modelli Claude nel proprio listino (Haiku, Sonnet, Opus, Fable, con i prezzi nel documento sui provider). Il piano Free non lascia scegliere il modello. Pro costa 10 USD al mese. Pro+, che la pagina marketing associa ai modelli premium incluso Opus, costa 39 USD, sopra i 20 euro. I crediti inclusi si esauriscono e l’eccedenza si paga. Un repository privato è nel perimetro normale di Copilot per chi ha l’abbonamento; non ho una clausola letta che lo vieti, e non ho una clausola letta che prometta zero retention. I modelli Fable, nella nota della pagina modelli Copilot, prevedono in modo predefinito che Anthropic conservi prompt e output per i classificatori di sicurezza, con una finestra di zero-retention solo per imprese approvate fino a fine 2026.

Copilot non è stato collegato su questo PC: l’estensione `gh` non c’è.

## Aggregatori

OpenRouter vende l’inferenza al listino del provider più una fee sui crediti. Non ho trovato, nel piano Free, un modello Claude. Non ne dichiaro uno. Un Claude su OpenRouter, se presente, va trattato come a pagamento e va riletto l’id esatto il giorno dell’uso. OpenHands documenta modelli instradati marcati Free, e il 12 novembre 2026 il modello citato è DeepSeek V4 Flash, non Claude. La stessa pagina dice che l’etichetta Free è promozionale e cambia.

## Quote promozionali e abbonamenti

Non ho attivato trial. Kilo Pass parte da 19 USD al mese di crediti, con fee del 5% sull’acquisto, ed è un abbonamento di inferenza, non una quota Claude. Roomote, il successore commerciale citato per Roo, parte da 49 USD al mese secondo una fonte secondaria del 1 ottobre 2026: non è una strada gratuita e non è stato verificato sul sito il 12 novembre.

## Alternative di qualità vicina, senza chiamarle Claude

Sul disco, l’unico modello provato è Ministral 3B. Trova un difetto aritmetico e riassume un testo corto; non ha prodotto una funzione di test pytest. In cloud, i candidati a basso costo letti oggi sono `gemini-3.5-flash-lite` (free tier con uso dei dati per migliorare i prodotti, oppure 0,30 / 2,50 USD per milione a pagamento) e Groq `openai/gpt-oss-20b` (0,075 / 0,30 USD per milione sul piano developer). Nessuno dei due è stato eseguito. Non sono equivalenti a Claude su un refactor di NEXUS finché un bake-off isolato non lo misura.

## Rifiuto

Nessun proxy non ufficiale, nessuna credenziale riusata, nessun aggiramento di quota. Se serve Claude in modo continuativo, la via è l’API o un abbonamento Copilot/Claude già intestato all’utente, con un tetto deciso prima, non una quota gratuita anonima.
