# CC-01 · Architettura d’integrazione

**Decisione proposta, 11 novembre 2026.** Realizzare una vista operativa React in un workspace isolato, con fixture locali e adattatori per sole letture approvate. La futura integrazione nella SPA esistente è una decisione di rilascio separata. Questa fase di piano usa l’[inventario](../NEXUS_CC00_DISCOVERY/EXISTING_SYSTEM_INVENTORY.md), l’[architettura](../NEXUS_CC00_DISCOVERY/ARCHITECTURE_AND_DEPENDENCIES.md), il [confronto](../NEXUS_CC00_DISCOVERY/ONLINE_TECHNOLOGY_COMPARISON.md), i [confini](../NEXUS_CC00_DISCOVERY/NON_INTERFERENCE_PLAN.md) e la [roadmap](../NEXUS_CC00_DISCOVERY/RECOMMENDED_ROADMAP.md) di CC-00. Il lavoro incrementale riguarda percorsi di lettura, autorizzazioni e differenze fra revisioni.

| Componente esistente | Riuso senza modifiche al produttore | Adattamento nel CC |
|---|---|---|
| Visual Floor | Layout, diagnostica di risposta, schema di freschezza e comportamento di polling a scheda visibile. Riferimento alla pagina esistente per il dettaglio | Riprendere componenti di presentazione e logica pura. Costruire una lista CC di fonti indipendente da `LIVE_READS`, che include `/ready`. Il launcher reale resta fuori dal prototipo. [Floor](https://github.com/starmarketkiller/MAX/tree/16eff18/frontend/src/command), [polling](https://github.com/starmarketkiller/MAX/blob/16eff18/frontend/src/lib/useVisiblePolling.js) |
| Backend Render | Liveness e build identity pubbliche. Metadati deploy disponibili al momento del piano tramite connettore esistente | Il prototipo usa metadati come snapshot datato, senza dipendenza dall’API Render. Liveness misura la raggiungibilità HTTP. Readiness resta un controllo Render. [Compatibilità](RENDER_GITHUB_COMPATIBILITY.md) |
| Dashboard Trading | Dashboard e `/app/execution` già presenti nel sorgente live. EA status/health ed execution snapshot disponibili come proiezioni autenticate | Usare fixture o export redatto per modalità dichiarata, disponibilità e timestamp. Snapshot ricco e connessione SQLite richiedono revisione prima di un eventuale polling. [ExecutionPage](https://github.com/starmarketkiller/MAX/blob/16eff18/frontend/src/pages/ExecutionPage.jsx), [read model](https://github.com/starmarketkiller/MAX/blob/16eff18/server/execution_read_model.py) |
| Telemetria e dati | EA WebBridge alimenta lo stato. Dukascopy espone un file di progresso storico con una GET pubblica verificata. Render espone metriche tramite connettore | Mostrare heartbeat EA, copertura storica e stato del servizio come fatti distinti. Proiettare solo conteggi, date e campi di stato approvati. Il gateway inferenza e i bridge locali richiedono prove e ambiti distinti. [WebBridge](https://github.com/starmarketkiller/MAX/blob/16eff18/MQL5/Include/NEXUS_v1/NXS_WebBridge.mqh), [Dukascopy status](https://github.com/starmarketkiller/MAX/blob/16eff18/server/app.py#L2390) |
| Jarvis ledger e workflow | Stati, trace, result packet e registry già implementati. Letture protette sul live con differenze di scope rispetto a main | Consumare fixture o export per utente/tenant fornito da Cursor. Ledger e queue restano al produttore. Separare registry dichiarativo, heartbeat osservato e stato del task. [Ledger](https://github.com/starmarketkiller/MAX/blob/16eff18/server/orchestrator_v1/core/ledger.py), [contratti agenti](AGENT_INTEGRATION_CONTRACTS.md) |
| Research e rapporti | La vista `/app/research/control-plane` ha shell HTML osservata in CC-00. `/app/research/intelligence` e la relativa API risultano da main | Indice CC con metadati e riferimenti approvati. Report completi nel sistema proprietario. [Router live](https://github.com/starmarketkiller/MAX/blob/16eff18/frontend/src/App.js), [router main](https://github.com/starmarketkiller/MAX/blob/111431a/frontend/src/App.js) |

## Flusso dati

```mermaid
flowchart LR
    A["Fixture e snapshot approvati"] --> V["Validazione e proiezione CC"]
    B["Letture pubbliche verificate e opzionali"] --> V
    V --> S["Provenienza, stato e scadenza per fatto"]
    S --> U["Vista operativa locale"]
    U --> D["Dettagli nei sistemi proprietari"]
```

L’adattatore valida la sorgente, il formato, lo scope, la dimensione e la freschezza prima di creare il record UI. Cache in memoria per sessione e scope, con cancellazione al cambio d’identità. Il prototipo funziona offline con fixture anche quando le letture live sono disabilitate. Collegamenti operativi futuri tramite adattatore same-origin o lettore locale vincolato, se CORS impedisce la lettura diretta. Nessun proxy generico e nessun cambio a Render o all’autenticazione per rendere possibile il prototipo. [Matrice di sicurezza](ENDPOINT_SAFETY_MATRIX.md), [MVP](MVP_IMPLEMENTATION_PLAN.md).

## Alternative aggiornate e costi

| Opzione | Compatibilità e costo incrementale | Decisione |
|---|---|---|
| React esistente e file JSON locali | Riusa React 18.3.1 e i test del frontend. Nessun servizio aggiuntivo. Impegno su schemi, fixture, accessibilità e prove di compatibilità | Scelta MVP. Lavorare con la toolchain disponibile quando autorizzati. [Manifest frontend](https://github.com/starmarketkiller/MAX/blob/111431a/frontend/package.json) |
| Uptime Kuma 2.5.9, MIT | Copre HTTP/TCP. Richiede processo sempre acceso, volume e backup per lo storico. La sonda HTTP da autorizzare è liveness | Valutare se serve storico indipendente di uptime. [Release](https://github.com/louislam/uptime-kuma/releases/tag/2.5.9), [installazione](https://github.com/louislam/uptime-kuma/wiki/%F0%9F%94%A7-How-to-Install) |
| Prometheus, Grafana OSS e OTel | Riferimenti CC-00: 3.16.0 Apache-2.0, 13.3.1 AGPL-3.0, Collector 0.165.0 Apache-2.0. Servono storage, sorgenti, retention e protezione UI. Il Collector necessita di una destinazione | Rivedere dopo un requisito di serie storiche o trace. [Prometheus](https://prometheus.io/docs/prometheus/latest/storage/), [Grafana](https://grafana.com/licensing/), [OTel](https://opentelemetry.io/docs/collector/) |
| Dagu o Temporal self-hosted | Dagu 2.26.0 GPL-3.0 e Temporal 1.32.2 MIT, riferimenti CC-00. Introducono runtime, persistenza e lavoro operativo sovrapposti a Jarvis | Tenere il ledger Jarvis come fonte per il MVP. [Dagu](https://docs.dagu.sh/), [Temporal](https://docs.temporal.io/self-hosted-guide) |
| Nuovo servizio Render Free | Filesystem effimero, inattività e quote condivise. Un disco persistente richiede servizio a pagamento | Il prototipo locale evita queste dipendenze. Il backend Starter rimane un costo esistente. [Render Free](https://render.com/docs/free), [dischi](https://render.com/docs/disks) |
