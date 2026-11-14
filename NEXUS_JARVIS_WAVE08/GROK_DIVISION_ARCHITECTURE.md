# Grok Division

Nessun bot è stato creato o configurato. I sei ruoli sono un organico massimo, subordinato a Jarvis. HERMES è il ruolo concettuale del bot già dedicato alle email: questo documento non ne cambia nome né interfacce.

| ID | Ruolo | Uscita attesa | Stato |
|---|---|---|---|
| ATLAS | Research Intelligence | Note su modelli e architetture, con fonte | Non creato |
| SENTINEL | Quality & Risk | Audit e regressioni | Non creato |
| ARCHIVIST | Knowledge Engineering | Indici e documenti, senza allargare l'allowlist | Non creato |
| FORGE | Engineering Laboratory | Prototipi e test isolati | Non creato |
| SCOUT | Opportunity Intelligence | Opportunità, senza spesa | Non creato |
| HERMES | Communication Manager | Bozze. Nessun invio senza sì | Non creato. Già il ruolo email, non riconfigurato |

## Contratto comune

Ogni bot, quando esisterà, avrà: agent ID, ruolo, capacità, strumenti, input, output, ambiente, autorizzazioni, budget, timeout, evidenze, stato, revisione, errori. Manca uno di questi campi e il worker non parte. In questa wave il contratto è solo la lista: non c'è un runtime.

## Regole

Jarvis coordina. I bot non allargano i propri privilegi, non aprono MAX, il Vault o le credenziali, non inviano email, non fanno operazioni finanziarie e non producono un risultato verificato senza prove. Un testo di Grok resta `SOURCE_CLAIM_UNVERIFIED` finché non ha una prova distinta.

L'ordine preliminare è ATLAS, SENTINEL, ARCHIVIST, FORGE, SCOUT, HERMES. È un'ipotesi. Il valore e il costo possono cambiarlo, e nessuno di questi sei è il passo successivo: prima restano il collaudo della finestra e l'isolamento dei worker.
