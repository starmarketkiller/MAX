# Autorizzazioni richieste

Nessuna di queste azioni è stata eseguita. Il benchmark cloud resta fermo finché non arriva un sì esplicito, separato per ciascun provider. Le chiavi non vanno incollate in chat: vanno messe nell’ambiente utente con il nome indicato, da una sessione dell’utente.

## OpenRouter — bloccato

Serve un account, l’accettazione dei termini e una chiave nuova in `OPENROUTER_API_KEY`. La carta non risulta obbligatoria per gli id `:free`.

Il sì, se dato, autorizza solo questo: creare l’account gratuito, generare una chiave, ed eseguire T1–T3 sull’id fisso `cohere/north-mini-code:free`, con divieto di fallback verso id a pagamento e divieto di `openrouter/free`. Dati sintetici soltanto. Prima del sì va anche deciso se il piano Free, che in tabella non ha il routing per policy dati, è accettabile per quel testo sintetico.

## GroqCloud — bloccato

Serve un account, l’accettazione dei termini e una chiave nuova in `GROQ_API_KEY`. La carta non serve per il piano Free. Serve se si passa al Developer.

Il sì, se dato, autorizza solo il piano Free e T1–T3 su `openai/gpt-oss-20b`, un tentativo per task, dati sintetici, senza batch e senza fine-tuning. Lo spend limit del Developer non si attiva perché il Developer richiede un pagamento.

## Gemini — bloccato, e in più il billing è in dubbio

Serve un account Google, l’accettazione dei termini e una chiave in `GEMINI_API_KEY` oppure `GOOGLE_API_KEY`.

In più: l’Italia è una regione disponibile, e allo stesso tempo il forum ufficiale riporta che agli utenti SEE vengono offerti solo Paid Services e che il billing sposta il progetto al tier 1. Accendere la fatturazione è un’azione vietata da questa missione finché non c’è un sì specifico.

Il sì va spezzato in due. Il primo autorizza a verificare, dallo stesso PC, se AI Studio emette una chiave senza billing e senza carta. Il secondo, solo se il primo fallisce, autorizza o rifiuta l’accensione del billing. Senza il primo sì non parte nessuna chiamata, neanche «per vedere se il free tier risponde».

## Cosa può procedere senza queste firme

La baseline Ministral, la politica di routing spenta, e questo rapporto. Sono già nel branch.
