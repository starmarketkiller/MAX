# Qualità delle risposte e data 2023

Non è stata inviata una nuova domanda al gateway sulla porta 8765. I risultati sotto sono letture e prove sintetiche.

## Prompt desktop

`JARVIS_DESKTOP_CHAT_PROMPT` inizia con "Sei Jarvis". Non contiene `2023` e non contiene una data di aggiornamento. Il prompt Telegram resta "Sei Mistral" e non contiene il prompt desktop. Il test `test_desktop_prompt_has_no_verified_cutoff_and_a_claim_is_qualified` copre questa lettura.

Il prompt dice anche che, senza un blocco dati del programma, lo stato NEXUS è `UNKNOWN`. `Invia` non aggiunge quel blocco.

## Contesto del gateway

`build_chat_prompt` concatena il prompt di canale, al più dodici turni e la frase nuova. Non aggiunge report, profilo, coda o una data di taglio.

Il processo 19680 chiama Ollama su `/api/generate` con il modello `ministral-3:3b`. Ollama applica il template del modello, salvo una modalità raw che questo gateway non usa.

## Metadati del modello

Lettura locale di `http://127.0.0.1:11434/api/show` per `ministral-3:3b`, il 13 novembre 2026. Il modello in elenco risulta modificato il 11 novembre 2026, 21:59 Europe/Rome.

La frase è nel `modelfile` e nel `template`:

`Your knowledge base was last updated on 2023-10-01.`

Non è una frase del prompt Jarvis. È il motivo per cui il modello può citare il 2023 anche quando il prompt desktop non lo fa. I campi del template non contengono `2024` né `2025`. La parola `cutoff` non compare. La parola `knowledge` compare in quella istruzione.

## Comportamento coperto dai test

Senza fonti, `qualify_cutoff` toglie dalla risposta visibile le formule "aggiornato al 2023", "aggiornata a ottobre 2023" e la frase inglese del template. Aggiunge la nota che la data non è verificata e non è un dato NEXUS.

Con una fonte sintetica, `distinguish_sources` tiene la citazione, il tipo, la data e la verifica su righe separate dalle conoscenze generali.

Queste funzioni stanno nel desktop. Il processo della finestra già aperto non le ha caricate. Il template Ollama non è stato modificato: la correzione vale per il testo mostrato, non per i pesi del modello.

Una frase storica che non usa quelle formule resta com'è. Il rischio residuo è una formula di aggiornamento legittima che coincide con il filtro.
