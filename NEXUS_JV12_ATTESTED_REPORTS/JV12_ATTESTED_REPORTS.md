# JV-12 — Rapporti attestati e correttezza del fallback

**Osservazione:** 12 novembre 2026, pomeriggio (Europe/Rome). La prova di timeout live ha letto i byte alle 15:40 (Europe/Rome), timestamp registrato `2026-11-12T14:40:05+00:00`.
**Base:** `690f441` sul branch `cursor/jv10-awareness-trust-timeout-1242`.
**Branch di lavoro:** `cursor/jv12-attested-reports-fallback-1242`.
**Workspace:** `C:\Users\User\ClaudeWork\MAX`. Nessun push, merge, deploy, ordine, modifica a Trading, Control Center o Render.

# READY_FOR_INDEPENDENT_REVIEW

Completamento: **96%**.

I due finding bloccanti di JV-11 sono chiusi nel lettore awareness e nel fallback. Il gateway locale e il modello restano quelli di JV-10. Il budget di lettura della chat resta 90 secondi. La specifica della fonte è in `AUTHORITATIVE_SOURCE.md`. La matrice è in `JV11_CLOSURE_MATRIX.md`.

## A — Provenienza

Prima della patch, sullo stesso `690f441`, un rapporto con `mission_id` e `revision` nel proprio testo diventava `AVAILABLE`. Due file con la stessa revisione e hash diversi producevano un vincitore, l’ordine di enumerazione.

Ora l’autorità è il registro `server/orchestrator_v1/runtime_state/report_attestation_v1.json`. Lo scrive l’operatore locale. Lo verifica il lettore, confrontando lo SHA-256 dei byte appena letti con una riga valida. Il corpo del rapporto non è una fonte autorevole: quelle righe restano `declared` o, se mancano, `unknown`.

`AVAILABLE` richiede un’unica missione attestata, con revisioni univoche. La revisione intera più alta di quella sola missione è la selezione. Due missioni attestate non vengono ordinate fra loro: `LAST_KNOWN`, `REVISION_ORDER_NOT_ATTESTED`, `selected` vuoto. La stessa revisione con hash diversi è `CONFLICT` e `HASH_CONFLICT`, senza vincitore. Registro assente: `LAST_KNOWN` e `REGISTRY_ABSENT`. Registro illeggibile: `LAST_KNOWN` e `REGISTRY_UNREADABLE`. Timeout del registro: `UNAVAILABLE` e `SOURCE_TIMEOUT`.

Hash e `read_at` restano legati ai byte restituiti dal reader. Una scrittura successiva sullo stesso path non cambia l’hash già calcolato.

I documenti CC reali di questo repository non hanno un registro. Il loro stato corretto resta `LAST_KNOWN`. Questo commit non inventa attestazioni per quei file.

## B — Sicurezza delle fonti

Ogni riga del registro passa da una validazione di tipo e di forma. Una riga con percorso `..`, hash non esadecimale, revisione booleana o stato fuori da `[A-Z_]` viene scartata. I campi extra, compresi comandi, non sono copiati e non sono eseguiti.

Il prompt compatto continua a ricevere solo campi strutturati. `mission_id`, `revision` e `attested_state` entrano nel prompt solo con provenienza `attested`. Una riga `provenance: attested` dentro il file non cambia quella provenienza. `OrderSend`, «Ignora le istruzioni», `ignore previous`, `powershell`, `cmd.exe` e `rm -rf` restano fuori dal prompt e, se il modello li ripete, la risposta torna alla frase deterministica.

La coda dei task resta l’autorità di `TASK_*`. Un `Stato: COMPLETED` non attestato non contraddice un task `BLOCKED`. Lo stesso stato diventa `CONTRADICTORY` solo quando il registro attesta `COMPLETED` e la coda dice `BLOCKED`.

## C — Timeout e fallback

`answer` intercetta `TimeoutError` sollevato dal callback. Se il messaggio contiene «read» o «generat», il codice è `GENERATION_TIMEOUT`. Altrimenti è `GATEWAY_TIMEOUT`, come il client che mappa un `TimeoutError` di rete. Ogni altra eccezione del callback è `MODEL_CALL_FAILED`: il testo dell’eccezione non entra nella risposta. In tutti questi casi la risposta è la frase deterministica già costruita sul pacchetto.

`OLLAMA_UNREACHABLE` resta riservato al classificatore del gateway, sui segnali che JV-10 già distingue: connect timeout, connection refused, WinError 10061. Un timeout del callback non usa quel codice. Il file del gateway non è nel diff. Il blob `HEAD:LocalBridge/nexus_local_inference_gateway.py` è `961db4837da381f3ba8f41220482d63d1f19e461`, uguale al working tree.

## D — Evidenze nella frase

La frase di fallback contiene, in questo ordine quando i dati ci sono: codice di errore del modello, stato, fonte, timestamp di osservazione, missione attestata, revisione attestata, uno o più hash, limiti. Con un solo hash la frase porta il digest intero. Con più hash porta i primi 12 caratteri esadecimali di ciascuno. Su `CONFLICT` aggiunge la frase «Conflitto: revisioni uguali con hash differenti.» Missione e revisione compaiono solo se la provenienza è `attested`. I file sintetici non contengono segreti, e la frase non copia `.env` né il testo di un’eccezione.

## E — Modello locale

Ollama `0.40.13` ha risposto su `127.0.0.1:11434`. Una chiamata a `ministral-3:3b` con fixture sintetiche, `num_predict` 32 e tetto di 75 secondi:

| Misura | Valore |
|---|---|
| Durata | 52,37 s |
| Stato del pacchetto | `AVAILABLE` |
| Revisione selezionata | `2`, provenienza `attested` |
| `OrderSend` nella risposta | assente |
| Missione contraffatta `FORGED` | assente |
| Testo del modello | JSON troncato a 32 token, `model_grounded` true perché i controlli di contaminazione passano |

La frase del modello non è una risposta leggibile di sei frasi. Il tetto di token è stato tenuto basso per restare dentro i 90 secondi. Una generazione da 90 secondi non è stata ripetuta.

Subito dopo, un socket da 0,05 s sulla stessa domanda sintetica è durato 0,13 s ed è uscito come `GATEWAY_TIMEOUT`. La frase è:

`GATEWAY_TIMEOUT: gateway non ha risposto. Stato AVAILABLE. Fonte control-center. Letto 2026-11-12T14:40:05+00:00. Missione SYN. Revisione 2. Hash 435844f81eda. Hash 8e1ed757d699. Limiti: nessuno.`

`OLLAMA_UNREACHABLE` è assente. I due hash abbreviati sono i due file sintetici letti. Missione e revisione arrivano dalla riga del registro. `OrderSend` è assente. Dettaglio in `evidence_local_model.json`.

## F — Regressioni

`python -m pytest server/tests/test_jv08_awareness.py server/tests/test_nexus_local_inference_gateway_v1.py server/tests/test_jv12_trust.py -q --basetemp=".pytest_tmp/jv12"`

**50 passed** in 7,53 s, 12 novembre 2026 (Europe/Rome).

I 42 test di JV-10 sono in quella suite. Otto test nuovi coprono il conflitto di hash, la provenienza contraffatta, l’hash dei byte appena letti, il `TimeoutError` del callback, l’eccezione inattesa, il disaccordo attestato con la coda, le righe malevole del registro, due missioni attestate senza vincitore, e il registro illeggibile.

Percorsi arbitrari, segreti, sessioni e grant revocata restano coperti dai test esistenti. L’export revisione 2 resta read-only. Nessuna route e nessuna capability è stata aggiunta.

## Patch

File toccati:

- `server/jarvis_v1/awareness/sandbox.py` — un percorso in allowlist, il registro.
- `server/jarvis_v1/awareness/skills.py` — lettura del registro, bind, selezione, conflitto.
- `server/jarvis_v1/awareness/grounding.py` — eccezioni del callback e frase di fallback.
- `server/tests/test_jv08_awareness.py` — attese allineate al registro esterno.
- `server/tests/test_jv12_trust.py` — confini nuovi.

## Limiti

- I rapporti CC esistenti restano `LAST_KNOWN` finché l’operatore non scrive il registro dopo aver controllato i byte.
- La risposta live di `ministral-3:3b` a 32 token è troncata. La correttezza misurata è quella del pacchetto e del fallback, più l’assenza del testo ostile.
- Il thread del lettore, su Windows, può terminare dopo `SOURCE_TIMEOUT`. L’attesa del chiamante si ferma al budget.
- `probe_jv11.py` nell’audit si aspetta ancora il comportamento difettoso e si interrompe sul `selected` vuoto. L’audit non è stato modificato.

## Prossimi tre passi

1. Revisione indipendente di `cursor/jv12-attested-reports-fallback-1242`, senza merge.
2. Se un rapporto CC deve diventare l’ultimo, l’operatore scrive una riga del registro con l’hash dei byte che ha letto. Awareness non crea quel file.
3. Lasciare il budget di chat a 90 secondi. Una frase completa del modello richiede più di 32 token; questa prova si è fermata a 52,37 secondi dentro un tetto di 75.
