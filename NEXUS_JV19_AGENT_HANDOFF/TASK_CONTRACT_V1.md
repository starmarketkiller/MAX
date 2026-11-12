# Contratto di task

Il contratto di intento resta `contracts/task-manifest.schema.json`, `TASK_MANIFEST_V1`. Ha già `task_id`, titolo, obiettivo, priorità, rischi, capacità, file consentiti e vietati, dipendenze, bloccanti, artefatti, criteri, verifier, executor preferito, fallback, approvazione, tenant e scope. Lo schema rifiuta campi extra. JV-19 non lo allenta e non crea una seconda coda.

I campi di assegnazione che il manifest non deve contenere vivono in un sidecar `HANDOFF_ASSIGNMENT_V1`, sullo stesso record della coda, accanto a `action` e `action_params`. Il manifest descrive l’intento. Il sidecar descrive il permesso concesso per una corsa. Il record descrive lo stato.

## Identità

`task_id` continua a nascere da `new_task_id()` e a rispettare `^TASK_[A-Za-z0-9_]+$`. È unico nella coda: `submit` rifiuta il duplicato. `project_id` sta nel sidecar, non si sostituisce al `task_id`. Una missione umana (`JV-19`, `CC-01`) può raggruppare più task. L’awareness già distingue l’assenza del report dal fallimento: il `project_id` non diventa uno stato.

`run_id` identifica una corsa, non il task. Un retry dopo riconciliazione riceve un `run_id` nuovo e conserva il `task_id`.

## Sidecar

Campi obbligatori del sidecar, tutti scritti dal dispatcher o dall’operatore, mai dall’agente assegnato:

| Campo | Origine | Regola |
|---|---|---|
| `project_id` | operatore | Raggruppa. Non autorizza |
| `requested_agent` | manifest tradotto | Preferenza. Può restare vuota |
| `assigned_agent` | dispatcher | Un solo agente per `run_id` |
| `baseline_commit` | git verificato | SHA letto prima dell’avvio, non dichiarato dall’agente |
| `files_allowed` | copia congelata del manifest | L’agente non aggiunge percorsi |
| `files_forbidden` | copia congelata, include Vault, segreti, trading e deploy se il task non li nomina | Il divieto vince sul consenso |
| `tools_allowed` | operatore | Elenco chiuso. Un comando fuori elenco ferma la corsa |
| `cost_limit` | budget della missione | Unità e tetto. `premium_allowed` del manifest resta il gate già esistente |
| `timeout_seconds` | operatore | Scadenza della corsa. Non è `estimated_runtime` |
| `prerequisites` | dipendenze e fatti esterni | Restano `WAITING_DEPENDENCY` finché il fatto non è vero |
| `pass_criteria` | copia di `success_criteria` | Il verifier li controlla. L’agente non li spunta |
| `evidence_required` | copia di `expected_artifacts` più hash e test | Mancanza di evidenza: report incompleto, non PASS |
| `risk_level` | manifest, scala A0–A5 già in uso | Nessuna scala nuova |
| `authorization` | `approval_required` più il sì umano se richiesto | Un agente non scrive questo campo |
| `independent_reviewer` | dispatcher | Diverso da `assigned_agent` e da chi ha visto la soluzione |
| `depends_on` | `dependencies` del manifest | Solo `task_id` già nella stessa coda |

## Permessi

Il sidecar è immutabile dopo `ASSIGNED`. Una richiesta dell’agente di allargare file, strumenti, costo o timeout produce un evento di rifiuto e lascia i campi com’erano. Il task non passa a `COMPLETED`.

`files_allowed` usa percorsi relativi alla radice dichiarata in `repo_scope`. Un percorso assoluto, un `..` o un symlink che esce dalla radice è un rifiuto prima dell’avvio. Il Radar 07 ha già mostrato che il controllo successivo dell’hash non sostituisce questo rifiuto.

## Separazione degli esiti

Il pacchetto risultato resta `RESULT_PACKET_V1`. In più il rendering distingue quattro righe, e nessuna sostituisce le altre:

1. esito dichiarato dall’agente;
2. test eseguiti dal verifier, fuori dal processo dell’agente;
3. review indipendente;
4. approvazione finale, solo se `approval_required` la chiede.

Il testo del report è un dato. Jarvis non esegue istruzioni trovate dentro quel testo. Il rendering di `task_handoff.py` continua a escludere il ragionamento interno del modello.
