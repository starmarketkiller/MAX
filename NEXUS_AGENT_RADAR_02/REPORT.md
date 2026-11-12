# AGENT RADAR 02 — tre provider gratuiti

**Data:** 12 novembre 2026 (Europe/Rome).
**Branch:** `cursor/agent-radar-02-three-provider-benchmark-1242`, sopra `1a7076f`.
**Budget speso:** 0 euro.
**Avanzamento:** 86%.

# NEEDS_ACCOUNT_AUTHORIZATION

La verifica dei listini è fatta. Il benchmark cloud no: su questo PC non c’è una chiave OpenRouter, Gemini o Groq, e crearla richiede registrazione e termini. Per Gemini, dall’Italia, i termini citati dal forum Google possono richiedere anche il billing. Le nove chiamate T1–T3 sono `NOT_RUN`. La baseline Ministral della missione 01 è intatta e non è stata ripetuta.

## Cosa regge

Il manifest 01 coincide con i file. I cinque modelli Ollama sono ancora elencati. Il catalogo pubblico OpenRouter, letto senza chiave, ha 16 voci a prezzo 0, di cui 13 con suffisso `:free` e 14 con i tool dichiarati. Groq documenta il tool use su tutti i modelli ospitati e un piano Free senza carta. Gemini documenta la function calling e include l’Italia tra le regioni disponibili.

## Cosa ferma il verdetto più alto

Manca l’account su tutti e tre. Il free tier Gemini da un IP italiano non è dimostrato senza billing. Due pagine Groq non dicono gli stessi limiti per `gpt-oss-120b`. La pagina termini Gemini è andata in timeout. La tabella Free di OpenRouter spegne il routing per policy dati, mentre la FAQ della stessa pagina dice che lo ZDR è su ogni piano.

Nessun modello cloud ha un punteggio. Nessuno può ancora sostituire una chiamata premium. La corsia leggera proposta per Jarvis resta Ministral. Le corsie intermedia, complessa e critica restano vuote.

## Prossimi tre passi

1. Un sì o un no, separato, per OpenRouter Free e per Groq Free, senza carta e senza incollare chiavi in chat.
2. Un sì o un no solo per verificare se AI Studio, da questo PC, emette una chiave Gemini senza billing.
3. Dopo quelle chiavi, rieseguire T1–T3 sugli id fissati in `MODEL_QUALITY_COMPARISON.md`, in una directory temporanea, e solo allora riempire le corsie vuote del router.

Ci si ferma qui.
