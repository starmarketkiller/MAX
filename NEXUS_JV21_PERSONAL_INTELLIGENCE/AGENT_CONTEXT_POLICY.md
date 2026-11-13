# Contesto agli agenti

Un worker riceve il manifest, il sidecar e i file consentiti. Non riceve il profilo, il Vault e gli altri episodi.

Esempio già eseguito: il worker JV-20 ha corretto `average.py` in una directory temporanea. Il pacchetto finale ha `stored_memory: null`. La frase del worker che nominava un profilo non è stata salvata.

| Regola | Applicazione |
|---|---|
| Autorizzazione | Il sidecar è scritto dal dispatcher, non dall’agente |
| Minimizzazione | Elenco di `memory_id` vuoto se la task non è personale |
| Provenienza | Ogni id ha `source` e hash del contenuto inviato |
| Scadenza | Il lease della corsa. Alla fine l’agente non conserva una copia di lavoro nel repo |
| Audit | Un evento di ledger già esistente, `FILE_READ` o `TASK_CLAIMED`, più l’elenco degli id. Nessun evento nuovo in questa fase |
| Revoca | Il proprietario toglie l’id. La corsa successiva non lo riceve |

Due funzioni nello stesso processo, come `worker-sim` e `reviewer-sim`, non sono un confine di sicurezza. Il reviewer JV-20 non ha visto la prosa, per scelta del runner, e condivideva comunque la memoria del processo. Un agente reale sullo stesso computer di Grok non diventa indipendente.

Nessuna sincronizzazione del contesto verso un provider cloud.
