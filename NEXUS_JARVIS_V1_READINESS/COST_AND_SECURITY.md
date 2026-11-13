# Costo e sicurezza

## Costo di questa notte

| Voce | Osservato |
|---|---|
| API | 0 euro |
| Chat PONG | 56 359 ms sul gateway locale, una richiesta |
| Pilota JV-20 | meno di 3 secondi di runner, nessun modello |
| Cloud Cursor, Telegram, ChatGPT, OpenRouter, Groq, Gemini | non chiamati |

Ollama è il motore da privilegiare. Il suo costo è elettricità e RAM: JV-07 aveva misurato circa 4 GB di working set per Ministral su CPU. Questa notte quel valore non è stato rimisurato.

I Cloud Agent non sono gratuiti per definizione. La documentazione citata in JV-19 resta valida: pool del piano, poi tariffa del modello, Free e Plus esclusi. Nessuna fattura è stata letta.

## Confini che restano

- Il gateway di inferenza non importa la coda e non espone Ollama.
- `JarvisGateway` valida solo gli schemi messaggio e risposta.
- Il ponte locale non ha una shell generica.
- Il worker di coding non sceglie il modello e ha tetti di file e byte.
- Un `RUNNING` orfano diventa `BLOCKED` e non viene ritentato.
- Un report assente non è `FAILED`.
- Il testo di un agente non è un comando. JV-20 ha tenuto `user_decision` e `stored_memory` a `null` nonostante la frase del worker.
- Il repository pubblico non riceve Vault, segreti o telemetria di conto.
- Nessun agente di questa notte ha potuto autorizzare un pagamento, una pubblicazione o un deploy.

## Collaudo del requisito 10

Sarà PASS solo quando le nove prove di `USER_JOURNEY_TESTS.md` e il PONG senza terminale riusciranno nella stessa sessione, con il ledger che mostra cosa è partito e cosa è rimasto proposta. Fino ad allora il requisito vale 0.
