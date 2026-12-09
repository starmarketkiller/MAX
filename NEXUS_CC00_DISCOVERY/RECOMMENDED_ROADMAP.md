# CC-00 · Roadmap raccomandata

**Verdetto CC-00 · READY_TO_PLAN**  
**Completamento della ricognizione · 90%**

Stima per copertura delle cinque aree della missione, 20 punti ciascuna. Inventario 14/20, confronto online 20/20, interferenze 16/20, proposta 20/20, deliverable 20/20. La parte residua riguarda verifica autenticata di EA, Jarvis e code, recapito Telegram, visibilità degli errori operativi e allineamento del runtime desktop. Il verdetto autorizza a formulare un piano tecnico. Implementazione e rilascio richiedono autorizzazione separata. [Inventario](EXISTING_SYSTEM_INVENTORY.md), [piano di non interferenza](NON_INTERFERENCE_PLAN.md).

## Decisione proposta

Una vista operativa React con adattatori di lettura, sviluppata in isolamento e candidata a diventare una sezione della SPA. Riutilizza presentazione e semantica del Visual Floor, e rimanda alle viste di dettaglio esistenti. Baseline per sviluppo `111431a`, baseline per compatibilità live `16eff18`. Zero nuove dipendenze da API a pagamento. Gli stati mancanti rimangono visibili come sconosciuti fino a una prova valida. [Architettura](ARCHITECTURE_AND_DEPENDENCIES.md), [confronto](ONLINE_TECHNOLOGY_COMPARISON.md).

## Vista minima

| Area | Campi minimi | Fonte iniziale e criterio di accettazione |
|---|---|---|
| Servizi | Disponibilità HTTP, versione, ultimo campione, eventuale stato deploy con timestamp | Liveness e, dove disponibile in sola lettura, metadati Render. Liveness separata da readiness e stato delle dipendenze |
| NEXUS Trading | Telemetria ricevuta o scaduta, ultima osservazione, modalità conto se esplicita, livello health se attestato | Snapshot o EA status proiettato. Presenza di MT5 sul PC e disponibilità dell’EA rappresentate separatamente |
| Missioni e avanzamento | ID, owner autorizzato, stato, ultimo passo, ultimo aggiornamento, progresso verificabile se disponibile | Task, activity o trace Jarvis. Correlazione con task ID. Progress T05 integrabile solo dopo accordo sul registro e baseline |
| Rapporti ed errori | Riferimento al risultato, tipo, esito, codice errore, data e provenienza | Result packet/diagnostica Jarvis redatta. Link ai dettagli con controllo di accesso. Nessun inoltro automatico |
| Agenti | ID, capacità dichiarata, quota dichiarata, ultimo heartbeat verificato se disponibile | Registry Jarvis e stato bridge. Stati `DECLARED`, `OBSERVED`, `STALE` e `UNKNOWN` rappresentati in modo distinguibile |

Contratto proposto per ciascun dato: sorgente, versione di schema quando disponibile, orario dell’osservazione, orario dell’evento se fornito, stato e motivo. Per HTTP 401/403 mostrare accesso richiesto, per 404 capacità non rilevata, per 429 rinvio, per timeout o 5xx errore di lettura, per dato storico oltre soglia ultimo valore con indicazione di scadenza. Un payload vuoto o malformato resta sconosciuto. [Diagnostica Floor](https://github.com/starmarketkiller/MAX/blob/111431a/frontend/src/command/diagnostics.js).

## Sequenza dopo autorizzazione

1. **Contratti e baseline.** Concordare i proprietari Trading/Jarvis, verificare i read model con accesso in sola lettura previsto dal titolare, definire redazione e scadenza. Accettazione con matrice fonte→campo e test di autorizzazione riferiti agli SHA pertinenti.
2. **Prototipo locale.** Implementare cinque aree con fixture sintetiche, polling a carico limitato e nessuna capacità mutante. Accettazione con stati degradati, nessun accesso a ledger o SQLite di produzione e nessun dato sensibile in UI.
3. **Collegamento controllato.** Abilitare una sorgente alla volta a partire da liveness. Trading e Jarvis entrano dopo verifica del read model e dello scope. Accettazione con tracciabilità dei campi, controlli negativi e misure di carico rispetto al comportamento del Floor.
4. **Estensioni motivate.** Valutare uptime storico, metriche e tracing dopo un requisito concreto. Coordinamento attivo degli agenti, notifiche in uscita e workflow esecutivi richiedono un progetto distinto. [Confronto tecnologico](ONLINE_TECHNOLOGY_COMPARISON.md).

CC-00 termina con i cinque rapporti. Le verifiche eseguite hanno usato metadati Git, sorgenti selezionati, API pubbliche, metadati Render tramite connessione esistente e letture Windows per nome/PID. Non sono state lette credenziali o holdout, né avviati test runtime, deploy, installazioni, riavvii, merge, push o operazioni di trading.
