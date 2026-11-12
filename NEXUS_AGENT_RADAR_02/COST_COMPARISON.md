# Confronto di costo

**Listini:** 12 novembre 2026 (Europe/Rome).
**Cambio, solo come ipotesi di lettura:** 1 USD = 0,92 EUR. Non è un cambio rilevato da una fonte in questa sessione.
**Task tipo, ipotesi, non una misura:** 8.000 token in ingresso e 1.000 in uscita. Le prove Ministral reali sono state più piccole (T1: 703 + 180).

Il budget di questa missione è 0 euro ed è stato rispettato: nessuna chiamata cloud, nessun acquisto.

## Il tetto è davvero un tetto?

| Provider | A 0 euro | Controllo di spesa | Cosa succede al limite |
|---|---|---|---|
| Ollama | sì, già in uso | nessuno in euro | si ferma il tempo CPU |
| OpenRouter `:free` | sì, dopo account, senza carta | la tabella Free segna i budget come assenti; il fermo pubblicato è 50 richieste al giorno e 20 al minuto | 429; un fallback verso un id a pagamento verrebbe addebitato, quindi va vietato nell’allow-list |
| OpenRouter a crediti | no, richiede acquisto | sul piano Standard la FAQ descrive un tetto di credito per chiave | senza quell’impostazione i crediti si consumano; la fee è 5,5% sull’acquisto, quindi 5 euro pagati non sono 5 euro di inferenza |
| Gemini free tier | non stabilito da questo PC in Italia | lo spend-cap del free è N/A | se il billing viene acceso, il progetto passa al tier 1: 10 USD ogni 10 minuti e cap di billing 250 USD, che non è un tetto da 5 euro |
| Groq Free | sì, dopo account, senza carta | rate limit, non una cifra | 429; i numeri precisi di `gpt-oss` sono in conflitto fra due pagine |
| Groq Developer | no, richiede un metodo di pagamento | spend limit documentato | il tetto va impostato nell’account prima della prima chiamata |

## Quattro scenari

**0 euro al mese.** Solo Ministral. Dipendenza da quote cloud: nessuna. Qualità: T1 e T2 parziali, T3 con assert verde. Costo per quella T3: 0. I tre provider non aggiungono task finché non c’è l’account. OpenRouter e Groq, dopo un’autorizzazione senza carta, entrerebbero in questa colonna con i tetti di richieste, non con un hard cap in euro. Gemini da questo PC no, finché la clausola SEE non è risolta senza accendere il billing.

**Massimo 5 euro al mese.** Nessun abbonamento di questa verifica costa 5 euro tondi e si ferma da solo. L’unico modo è un credito Groq o OpenRouter con tetto impostato prima, e quella è un’attivazione di pagamento che questa missione non fa. Ipotesi, se un giorno `gemini-3.5-flash-lite` fosse davvero a 0,30 / 2,50 USD per milione: una task tipo costa 0,0049 USD, circa 0,0045 EUR, cioè circa 1.100 task per 5 EUR. È aritmetica di listino, non una prova, e il cap di billing del tier 1 è 250 USD, molto sopra i 5 euro.

**Massimo 10 euro al mese.** Copilot Pro, già verificato nella missione 01, è 10 USD e continua a fatturare oltre i crediti. Non è un hard cap. 10 EUR di Groq Developer su `gpt-oss-20b` a 0,075 / 0,30 USD per milione danno una task tipo da 0,0009 USD, circa 12.000 task per 10 EUR, se lo spend limit è fissato a quella cifra e se il modello è quello. Qualità non misurata.

**Massimo 20 euro al mese.** La stessa corsia Groq, spend limit a 20 EUR, raddoppia il volume dell’ipotesi precedente. Copilot Pro+ a 39 USD non entra. Un modello Fable dentro Copilot, ai prezzi Copilot della missione 01 (10 USD input e 50 USD output per milione per Fable 5), costa circa 0,13 USD sulla task tipo: il tetto da 20 euro si esaurisce in poche decine di task lunghe, e prima se il contesto cresce.

## Costi fuori quota

La fee OpenRouter sui crediti. L’IVA, che la pagina prezzi dice esclusa. I tool built-in Groq e il grounding Gemini, non usati e non quotati in questa prova come gratuiti in ogni piano. L’eccedenza Copilot. Il passaggio Gemini a tier 1 se si accende il billing per sbloccare l’Italia. Nessuno di questi importi è stato speso.
