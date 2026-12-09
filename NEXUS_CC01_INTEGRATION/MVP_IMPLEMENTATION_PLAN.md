# CC-01 · Piano di implementazione MVP

**Verdetto · READY_FOR_ISOLATED_IMPLEMENTATION**  
**Completamento CC-01 · 95%**

Stima della missione di pianificazione su 100. Architettura 20/20, sicurezza 20/20, compatibilità 15/20, confini 15/15, MVP 15/15, documenti e integrità 10/10. I cinque punti residui riguardano la verifica runtime autenticata dei contratti protetti. L’implementazione isolata può essere autorizzata con fixture e trasporto finto. L’abilitazione produttiva delle fonti protette rimane fuori dal verdetto. [Compatibilità](RENDER_GITHUB_COMPATIBILITY.md), [matrice](ENDPOINT_SAFETY_MATRIX.md).

## Perimetro e schermate

| Sezione | Informazioni minime | Sorgente MVP e criterio di accettazione |
|---|---|---|
| Backend e servizi | Liveness, build, ultimo campione, origine, eventuale stato deploy e processo locale | Fixture, snapshot Render datato ed eventuali probe pubbliche consentite. Distinguere backend HTTP, deploy, readiness e singoli servizi. Un servizio sconosciuto rimane visibile |
| Trading e dati | Telemetria EA disponibile o scaduta, modalità attestata, copertura dati storici, aggiornamento | Fixture o export Claude per EA. Dukascopy status opzionale per storico. Mancanza di campione, inattività feed e assenza di connessione distinte |
| Missioni e agenti | Stato task, passo, avanzamento attestato, agente dichiarato e heartbeat se disponibile | Fixture o export Cursor. Percentuale solo con denominatore e revisione. Una missione può avere più task e più fonti senza sommare i progressi |
| Rapporti ed evidenze | ID, tipo, revisione, esito e riferimento autorizzato | Fixture o indice esportato. Gestire evidenza irraggiungibile, riferimento invalido e revoca. Nessun accesso diretto alle directory dei produttori |
| Errori, blocchi e prossime azioni | Codice redatto, sorgente, timestamp, stato e proprietario della prossima azione | Errori di lettura separati da errori del dominio. Le azioni sono testo e riferimenti autorizzati. Nessuna superficie di comando |

## Quattro stati per ogni fatto

| Stato | Regola |
|---|---|
| `LIVE_VERIFIED` | Osservazione live da fonte autorizzata e revisionata, payload valido, scope valido e dato corrente entro la finestra concordata. Un campione valido può attestare un servizio degradato o un agente offline. La ricezione di una risposta fresca non rende fresco un evento storico |
| `LAST_KNOWN` | Ultimo valore attendibile per lo stesso fatto, fonte e scope, con orario e motivo di scadenza. Applicabile a export validi datati o a errori transitori con cache lecita. Mai riusare dopo revoca o cambio identità |
| `UNVERIFIED` | Fonte o revisione non attestata, fixture sintetica, schema invalido, timestamp incoerente o prova insufficiente. Un registry può attestare una dichiarazione senza provare un heartbeat |
| `UNAVAILABLE` | Fonte disabilitata, 401/403, 404 per una capacità attesa, oppure guasto/assenza di dato senza valore precedente lecito. Indicare il motivo. Un elenco vuoto valido attesta soltanto la cardinalità dichiarata dal contratto |

**Precedenza.** Revoca o mismatch di scope elimina la cache. Per 429, 5xx o timeout si mostra `LAST_KNOWN` quando esiste un valore verificato e ancora lecito da mostrare, altrimenti `UNAVAILABLE`. Per schema, SHA o timestamp incoerenti si mostra `UNVERIFIED` e si sospende la sorgente coinvolta. Separare lo stato di evidenza dal valore di dominio e conservare la provenienza per ciascun campo. [Contratto dati](AGENT_INTEGRATION_CONTRACTS.md).

## Sequenza, criteri e arresto

1. **Autorizzare e isolare.** Creare un workspace separato per CC e fissare `111431a` come riferimento sorgente e `16eff18` per la compatibilità. Copiare o importare i componenti di presentazione compatibili. Preparare fixture con Claude e Cursor come revisori di schema. Nessuna dipendenza operativa da un loro rilascio.
2. **Implementare e collaudare offline.** Costruire adattatori, cinque sezioni e quattro stati. Testare proiezioni, accesso cross-scope, evidenze revocate, staleness, risposte vuote/malformate, 401/403/404/429/5xx, cambio SHA e assenza di qualsiasi richiesta mutante. Verificare che il prototipo funzioni a rete disabilitata. Le fixture espongono chiaramente la natura sintetica.
3. **Convalidare le sorgenti e decidere il collegamento.** Dopo revisione autorizzata, provare separatamente le letture pubbliche verificate. Per Trading e Jarvis usare prima export redatti approvati. Se serve un adapter live protetto, provare in ambiente isolato accessi a privilegi minimi, scope e assenza di effetti sullo SHA target. Ottenere approvazione separata per qualunque collegamento protetto o rilascio.

Per eventuali probe approvate: un ciclo per sorgente, scheda visibile, timeout breve e backoff su `Retry-After`. Proposta iniziale 60 s per health, 120 s per Dukascopy e version su inizializzazione/refresh esplicito con TTL. Nessuna integrazione con polling di comandi o readiness. Arresto del prototipo disattivando il lettore locale e azzerando la cache in memoria. [Matrice](ENDPOINT_SAFETY_MATRIX.md), [confini](AGENT_INTEGRATION_CONTRACTS.md).

## Rischi residui e decisioni aperte

| Rischio | Decisione prima del collegamento |
|---|---|
| Scope Jarvis live precedente alla correzione e payload tecnici ampi | Cursor valida export e test owner/tenant. Activity e diagnostica live restano fuori dall’allowlist |
| Snapshot Trading costoso e PRAGMA WAL nella connessione | Claude approva export ristretto o read model con garanzia di sola lettura, budget e semantica di freschezza |
| Divergenza di build o feed stale con HTTP 200 | Pin per SHA, test drift, timestamp evento, sospensione in caso di mismatch |
| CORS, protezione cache e accesso ai riferimenti | Restare offline fino a trasporto approvato, verificare privacy e link a origine vincolata |
| Duplicazione di UI, scheduler e telemetria | Riusare componenti di vista, mantenere gli stati autorevoli nei domini e rinviare strumenti aggiuntivi fino a un requisito misurabile |

CC-01 ha prodotto documentazione e manifest. Le verifiche hanno usato sorgente Git, metadati Render e tre GET pubbliche revisionate. Nessun deploy, merge, push, installazione, modifica di credenziali o comando EA.
