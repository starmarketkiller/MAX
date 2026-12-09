# CC-00 · Architettura e dipendenze

## Topologia riscontrata

`server/Dockerfile` compila la SPA React (manifest `^18.3.1`) su Node 24, poi avvia FastAPI 0.115.6 su Python 3.12 con Uvicorn 0.34.0. Render serve SPA e API dallo stesso servizio. `render.yaml` dichiara un disco SQLite sotto `/data`. La topologia accorpa i domini in `server/app.py`, punto di contatto fra Trading, Jarvis, autenticazione e HTTP. [Dockerfile](https://github.com/starmarketkiller/MAX/blob/111431a/server/Dockerfile), [Blueprint](https://github.com/starmarketkiller/MAX/blob/111431a/render.yaml), [dipendenze](https://github.com/starmarketkiller/MAX/blob/111431a/server/requirements.txt).

```mermaid
flowchart LR
  MT5["MT5 / EA"] -->|"WebBridge / telemetria"| API["FastAPI su Render"]
  API --- DB["SQLite /data"]
  API --> SPA["React: Dashboard / Floor / Research"]
  TG["Telegram"] <--> J["Jarvis"]
  J --- API
  J --> Q["Queue + Ledger + Dispatcher"]
  Q --> W["Worker / provider / LocalBridge"]
  Q --> E["Executive State e trace"]
  E --> API
```

## Contratti candidati e limiti

| Lettura o interfaccia | Proprietario e semantica | Decisione per CC |
|---|---|---|
| `GET /api/health` | Liveness pubblica, osservata 200 | Sonda primaria di raggiungibilità. Mostrare versione, timestamp e latenza del campione |
| `GET /api/ready` | Readiness nativa Render. Fa CREATE, DELETE e INSERT su `_readiness_probe`; controlla migrazioni, security e dispatcher | Lasciare a Render la sonda attuale. CC usa il segnale Render quando disponibile o una futura proiezione priva di scritture |
| `GET /api/ea/status`, `/api/ea/health`, `/api/execution/snapshot` | Proiezioni autenticate Trading. Status include più campi della card necessaria. Health senza EA ha fallback `demo=true` e score zero | Convalidare prima lo snapshot, preferire timestamp e provenienza della telemetria, trattare modalità assente come sconosciuta. Evitare più interrogazioni per la stessa card |
| `GET /api/jarvis/tasks/{task_id}`, `/diagnostics`, `/api/jarvis/activity`, `/api/jarvis/floor-workflow` | Queue e ledger, trace con owner/tenant in main, diagnostica tecnica. Activity legge tutti gli eventi prima di limitarli. Floor trace descrive workflow pertinenti | Consultazione per utente. Verificare scope sulla baseline live, ritornare stato, passo, orario ed errore redatto. Un elenco vuoto ha valore solo con contratto validato |
| `GET /api/jarvis/agents`, `/api/jarvis/dispatcher/status`, `/api/jarvis/local-bridge/status` | Registry dichiarativo, salute dispatcher e proiezione bridge con semantiche distinte. Esiste anche `/api/local_bridge/status` per host e comandi del bridge Trading | Provenienza separata per capacità e heartbeat. Proiettare contatori, evitare dump di comandi. Confermare autorizzazione per contatori globali |
| `GET /api/jarvis/executive-state`, `/api/company/overview`, `/api/jarvis/telegram/status` | Stato aggregato, proiezione aziendale e stato di configurazione Telegram | Riutilizzare schemi versionati dopo verifica. Per Telegram la configurazione e l’ultimo recapito verificato sono campi distinti |
| `GET /api/dukascopy_status`, `/api/research/control-plane/overview`, `/api/revenue/automation/status`, `/api/jarvis/approvals` | Sorgenti già referenziate dal Floor insieme a ready, executive, company, activity e dispatcher | Fonti secondarie. Riusare ove serve con allowlist di campi. Tenere Research e Revenue fuori dal calcolo di salute EA |

Evidenza riproducibile. [Route main e handler](https://github.com/starmarketkiller/MAX/blob/111431a/server/app.py#L1953), [readiness live con scritture](https://github.com/starmarketkiller/MAX/blob/16eff18/server/app.py#L2455), [Floor LIVE_READS](https://github.com/starmarketkiller/MAX/blob/111431a/frontend/src/command/live.js), [proiezione trace](https://github.com/starmarketkiller/MAX/blob/111431a/server/jarvis_v1/floor_workflow.py#L274), [registro agenti](https://github.com/starmarketkiller/MAX/blob/111431a/server/jarvis_v1/service.py#L2226).

## Missioni, progress e rapporti

Il task Jarvis, il workflow del Floor, un pacchetto locale di missione e il punteggio del nucleo desktop hanno chiavi e semantiche diverse. Per la V1 identificare ogni record con sorgente e ID, mostrare stato e ultimo passo dal ledger o dalla trace, e mostrare una percentuale solo quando esiste un denominatore versionato. T05 fornisce un precedente con schema e test separati sul branch desktop. L’accesso ai result packet deve passare da proiezioni autorizzate. [Piano desktop](https://github.com/starmarketkiller/MAX/blob/76a5dfb/docs/NEXUS_OPERATIONAL_CORE_DESKTOP_PLAN_V1.md), [T05](https://github.com/starmarketkiller/MAX/blob/3aa6670/server/executive_v1/nucleus_progress.py), [schema T05](https://github.com/starmarketkiller/MAX/blob/3aa6670/contracts/nexus-nucleus-progress-v1.schema.json).

## Notifiche e runtime locali

Jarvis integra webhook e invio Telegram. Trading ha anche il proprio `POST /api/notify/telegram`. Il gateway inferenza sotto `LocalBridge` e il bridge MT5 sono componenti distinti. Le modifiche desktop a gateway e startup possono essere più recenti del live. Nessuna operatività del tunnel o di Ollama è stata verificata. Per CC la rappresentazione di uno stato di notifica si limita a segnali già prodotti. [Telegram Jarvis](https://github.com/starmarketkiller/MAX/blob/111431a/server/jarvis_v1/telegram_adapter.py), [gateway](https://github.com/starmarketkiller/MAX/blob/111431a/LocalBridge/nexus_local_inference_gateway.py), [wiring MT5 laterale](https://github.com/starmarketkiller/MAX/tree/d5146c6/server/trading_v1).
