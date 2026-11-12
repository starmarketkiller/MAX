# Costi — quattro tetti

**Data dei listini:** 12 novembre 2026 (Europe/Rome).
**Cambio usato solo come ipotesi di lettura:** 1 USD = 0,92 EUR. Non è un cambio di mercato rilevato da una fonte in questa sessione.
**Task tipo, ipotesi:** 8.000 token in ingresso e 1.000 in uscita, una chiamata, nessun tool a pagamento. È più grande delle prove di oggi (T1 ha usato 703 + 180) e serve a non sottostimare.

Nessun provider qui garantisce un interruttore unico «fermati a N euro». Lo stop va messo nel router prima della chiamata. Dove il provider fattura l’eccedenza, il tetto nostro è necessario e non sufficiente: va anche disattivata l’eccedenza nell’account.

## 0 euro al mese

Solo Ollama. Dipendenza da quote cloud: nessuna. Task completabili: quelle che entrano nel contesto reale del modello e nel tempo CPU. Oggi T1 ha chiesto 70 secondi per un riassunto parziale, T2 24 secondi per un bug trovato a metà, T3 9 secondi per una correzione poi verificata. Qualità: sufficiente su un estratto e su una funzione di tre righe, non misurata su NEXUS. Costo per la sola T3 verificata verde: 0. Rischio di esaurimento: tempo e RAM, non una fattura. Limite: niente tool, output tagliato dal `num_predict`.

## Massimo 5 euro al mese

Nessun abbonamento Copilot ci sta con margine insieme a un hard cap, perché Pro è 10 USD e l’eccedenza continua. I 5 euro sono un tetto nostro su un pay-as-you-go.

Ipotesi Gemini `gemini-3.5-flash-lite` a pagamento, 0,30 e 2,50 USD per milione: una task tipo costa 0,0049 USD, circa 0,0045 EUR. 5 EUR / 0,0045 EUR ≈ 1.100 task, se il listino e il cambio restano e se non si pagano tool di grounding. Il free tier, se la quota del progetto basta, porta le stesse task a 0 finché dura, con il vincolo che Google può usare i contenuti. OpenRouter Free non ha budget di spesa: 50 richieste al giorno, poi stop del provider, 0 euro. Groq Free esiste, ma i numeri di RPM/TPM del free sono in conflitto fra due pagine ufficiali, quindi non stimo un volume. Cloudflare: 10.000 Neuroni al giorno. Con `@cf/meta/llama-3.2-1b-instruct` a 2.457 Neuroni per milione di input e 18.252 per milione di output, la task tipo pesa circa 38 Neuroni, cioè circa 260 task al giorno dentro il free, poi errore sul piano Free. Ipotesi di listino, non una prova.

Qualità di questi modelli su NEXUS: non misurata. Rischio: il free tier cambia o il progetto Gemini mostra una quota più bassa di quella sperata.

## Massimo 10 euro al mese

Copilot Pro è 10 USD, circa 9,20 EUR nell’ipotesi di cambio, con 1.500 crediti da 0,01 USD, cioè 15 USD di consumo incluso. È l’unico prodotto in questa fascia che è un abbonamento chiaro. Non è un hard cap: oltre i crediti, la pagina billing fattura. Prima di considerarlo un tetto da 10 euro va confermato nell’interfaccia che l’eccedenza sia spenta. Qualità: non misurata qui. Il piano Free di Copilot, a 0, è la prova possibile senza questi 10 euro, ma il modello lo sceglie il servizio.

In alternativa, 10 EUR di crediti Groq Developer su `openai/gpt-oss-20b` a 0,075 e 0,30 USD per milione: task tipo 0,0009 USD, circa 0,00083 EUR, cioè circa 12.000 task per 10 EUR. Il piano Developer chiede un metodo di pagamento e ha uno spend limit: quello è il controllo reale, da impostare a 10 EUR prima della prima chiamata. Qualità non misurata. I limiti developer letti sono 250K TPM e 1K RPM, larghi per questo volume; i limiti free restano quelli in conflitto.

## Massimo 20 euro al mese

Pro+ Copilot è 39 USD e non entra. 20 EUR coprono il Pro da 10 USD e lasciano circa 10 EUR di margine per Groq o Gemini, oppure 20 EUR tutti su Groq con spend limit a 20. Il volume Groq `gpt-oss-20b` raddoppia rispetto ai 10 EUR, stessa ipotesi, stessa assenza di misura. Claude via API ufficiale non ha un prezzo verificato in questa sessione: non entra nel conto. Fable e Opus dentro Copilot, ai prezzi Copilot, bruciano i crediti in poche task lunghe (Fable 5 a 10 USD input e 50 USD output per milione: una task tipo costa 0,13 USD, cioè 13 crediti, e un contesto da 100K costa molto di più).

## Costo per task verificata come corretta

L’unica task di oggi con un assert poi eseguito verde è T3 su Ministral, a 0 EUR. Non esiste ancora un costo cloud per task corretta, perché nessuna task cloud è stata eseguita.
