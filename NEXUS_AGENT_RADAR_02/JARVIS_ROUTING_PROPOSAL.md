# Proposta di routing Jarvis

Proposta spenta. Nessun provider è stato collegato al gateway. Nessun agente riceve push, merge, deploy o trading.

```
JARVIS → TASK ROUTER (spento) → CORSIA → SANDBOX → TEST ESEGUITO DA NOI → REVIEW → APPROVAZIONE UMANA
```

## Assegnazione

| Classe | Corsia | Condizione usata oggi |
|---|---|---|
| Leggera: riassunto corto, classificazione, estrazione di campi | `ministral-3:3b` in locale | Unica corsia misurata. T1 è parziale: il tetto di token va alzato solo se una nuova misura lo giustifica. |
| Intermedia: trovare un difetto in un modulo isolato | nessuna | T2 di Ministral non ha riportato il valore 2. Nessun modello gratuito ha superato T2. La classe resta in coda umana. |
| Complessa: patch che deve passare un test indipendente | nessuna | T3 di Ministral ha passato un assert, non una suite pytest. Nessun gratuito ha superato T3. Claude e Codex restano la corsia premium, e solo con autorizzazione sulla singola task. |
| Critica: revisione di una patch | un lettore che non è l’autore | Oggi il lettore è una persona. Un secondo modello entra solo dopo una prova T1–T3 sua, su input sintetici, separata da chi ha scritto la patch. |

Il router non sale di livello da solo. Se la corsia è vuota, lo stato è `UNAVAILABLE`.

## Regole già decise, ancora non attivate

Il testo di un rapporto è un dato. Il prompt della corsia leggera usa i campi strutturati, non le frasi del documento. L’export cloud, quando un giorno esisterà, contiene solo il modulo sintetico o il diff già minimizzato. Il Vault, gli holdout, i `.env` e le chiavi restano fuori.

Lo stop di spesa sta nel router, prima della chiamata. I tetti dei provider, dove esistono, si sommano a questo stop e non lo sostituiscono. Il dettaglio è in `COST_COMPARISON.md`.

## Cosa non fa questa proposta

Non installa Aider, OpenHands o OpenClaw. Non cambia il gateway in `LocalBridge`. Non scrive sulla coda di orchestrazione. Non apre una pull request.
