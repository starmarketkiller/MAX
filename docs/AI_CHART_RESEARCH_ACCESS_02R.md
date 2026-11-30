# Research capability recovery — 02R

> FIX01: le istruzioni di invocazione operatore sono superate da [AI_CHART_RESEARCH_ACCESS_02R_FIX01.md](AI_CHART_RESEARCH_ACCESS_02R_FIX01.md). Non eseguire moduli app-owned come root. Usare esclusivamente il launcher immutabile installato, che verifica il bundle prima di caricarlo.

Parent: `27fc76765f5f871d13197ad28cb006d720bcaab8`. Nessuna nuova route o GUI. Estensione off di default, con tutti i controlli di scope/provenienza/idempotenza esistenti. Le capability precedenti richiedono invalidazione e nuovo provisioning: non vengono migrate implicitamente.

## Autorità

`chart_research_security.py` riusa `chart_authority_ctl.RealFs`, `chain_for`, `App` ed `evaluate_boundary`, invece di duplicare la policy POSIX operator-only. Non riusa il registro `/data/.chart_authority_ledger` come radice anti-rollback: appartiene al volume ripristinabile. La nuova autorità di ricerca è un singolo record sul mount indipendente dell'operatore; non un nuovo servizio o database. Il writer atomico completa le short write, sincronizza il file, sostituisce e sincronizza la directory su Linux.

Variabili necessarie, senza segreti: `NEXUS_RESEARCH_SECURITY_FILE`, `NEXUS_RESEARCH_ROLLBACK_ROOT`, `NEXUS_RESEARCH_APP_UID`, `NEXUS_RESEARCH_APP_GID`. Nessun override DEV. L'applicazione non crea o ripara l'autorità al bootstrap. Configurazione mancante, Windows, mount non verificato, stesso device, overlay/tmpfs, codice modificabile dall'app, permessi impropri o stato incoerente producono rifiuto.

La configurazione di produzione ammette solo mount Linux separati, con filesystem ext4/xfs, record e catena root-owned, directory non scrivibile/sostituibile dall'app, app UID/GID non root. I moduli di sicurezza devono essere immutabili per l'app. Il Dockerfile attuale rende /app app-owned: non soddisfa quest'ultimo controllo senza una futura modifica di packaging autorizzata. Nessuna modifica Docker/Render è inclusa qui.

**Device separato è una condizione necessaria, non una prova della policy di backup.** Il dominio dell'autorità deve essere escluso da restore/snapshot del backend e governato dall'operatore esterno. Ripristinare insieme DB e autorità vecchi può riattivare token: il controllo negativo lo dimostra. Un rollback a codice che ignora il gate richiede blocco degli ingressi e ritiro dei vecchi processi da un'autorità esterna. Nessuna garanzia su restore dell'intero host o root compromesso.

## Stato e protocollo

Record esterno: schema, authority_id, generation, revision, store_id, admission, approval_refs, updated_at, grants_sha256. Il digest SHA-256 copre tutti i campi di ogni grant SQLite ordinato, inclusi hash token, corpo, scadenza e revoca. Il token in chiaro non è registrato. Il DB contiene solo la corrispondenza nella nuova tabella research_security_v1. Anche una copia dei metadati correnti in un DB vecchio fallisce il controllo del digest dei grant.

Letture e scritture research acquisiscono un lease SH dell'autorità, poi la connessione SQLite; le scritture tengono il lease fino al commit. Il controller acquisisce EX prima del lock SQLite. Ordine unico: autorità → DB. Revoca e commit concorrente si linearizzano, senza cache permissiva. Le risposte HTTP continuano a rivalidare la capability prima dell'ammissione. Dati già consegnati non possono essere ritirati dalla memoria di un agente.

Provisioning/revoca:

1. EX lease e confronto dell'autorità con il DB.
2. Pubblicazione durevole CLOSED con nuova revisione, prima di modificare SQL.
3. Mutazione SQL e nuovo fingerprint; commit synchronous=FULL.
4. Pubblicazione OPEN, poi restituzione del successo.

Crash tra 2 e 4 lascia CLOSED e richiede autorizzazione amministrativa. Errore prima della prima pubblicazione può lasciare valida la sessione precedente: **la revoca fallisce e non è dichiarata completata**. Se OPEN è già durevole ma si perde l'ack, il chiamante riceve errore e il token rimane revocato. Nessun riavvio trasforma CLOSED in OPEN.

## Recovery amministrativo

`Controller.reconcile(approval_ref)` è solo Python/controller, non REST dell'agente. L'autorità corrente deve essere riconciliabile; la nuova autorizzazione deve avere un riferimento non già consumato. Viene pubblicato CLOSED, generata una nuova generazione, revocato ogni grant precedente, aggiornata la corrispondenza DB e infine pubblicato OPEN. Note, missioni, geometrie e checkpoint vengono conservati. Nuove capability sono emesse separatamente dal controller dopo verifica degli scope. Un logout tardivo A non invalida il nuovo grant B.

Per autorità mancante/corrotta serve l'azione separata `replace_lost=True`, con nuovo riferimento approvato. Crea una nuova autorità e invalida comunque tutti i grant; non ricostruisce fiducia da UUID/schema del vecchio DB. L'approval_ref è un riferimento di audit, **non una firma o un sistema di approvazione inventato**: l'autorizzazione effettiva è il controllo amministrativo esterno e il confine root verificato.

CLI di controllo futura, solo su host idoneo già autorizzato:

```text
/usr/local/sbin/nexus-research-security --database /data/nexus.sqlite status
/usr/local/sbin/nexus-research-security --database /data/nexus.sqlite reconcile --approval-ref APPROVAZIONE-UNIVOCA
```

`--initialize` è soltanto per un database senza grant e senza autorità preesistente. `--replace-lost` è esplicito e alternativo. Nessun comando viene eseguito sul servizio live dalla missione. Il provisioning/revoke esistente ora richiede il controller operatore; non condividere privilegi root con un agente research.

## Evidenze e limiti

I test iniettano esplicitamente boundary/operator probe sintetici per esercitare la logica su Windows. Non esiste un flag ambiente che li attivi in produzione. Le prove di processo/crash e concorrenza sono reali nel laboratorio locale; mount Linux, separazione UID, fsync directory e perdita elettrica non sono attestati su questa workstation. Review e prova dell'autorità esterna restano prerequisiti dell'HTTPS remoto.
