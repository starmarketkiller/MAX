# AI Chart Research Access 02

Base: `e26e52831314e32b391a24bd09a97e5d47ab6f91`. REST headless e ricerca **RETROSPECTIVE_DISCOVERY**, senza nuovi motori, schermate o provider. Le 24 route Chart/Geometry/Discovery sono preservate. La paginazione corregge il caso `need=0` al confine mensile.

## Autorizzazione

L'estensione è **disabilitata di default**. Serve provisioning esplicito sul backend candidato e `NEXUS_RESEARCH_ACCESS_ENABLED=1`. Header: `Authorization: Research <capability>`. I segreti non vanno in URL, prompt, report o log. Hash SHA-256 della capability nello SQLite; expiry e revoca controllate su ogni richiesta, all'interno della transazione di scrittura e nuovamente all'ammissione della risposta. Il Bearer dashboard legacy non viene riabilitato in ambiente hardened.

Il provisioning `ResearchStore.provision` è una funzione del controller fidato, non un endpoint dell'agente. Registra actor, owner delegante, ruolo, dataset/versioni, finestre e sessioni consentite. Non esiste una route per emettere/rinnovare privilegi. Il database non viene ricreato dal servizio se manca: accesso fail-closed.

| Ruolo | Consente | Nega |
| --- | --- | --- |
| RESEARCH_READER | Catalogo ristretto, OHLC, vocabolari, sessioni/geometrie/eventi assegnati, missioni e checkpoint leggibili | Mutazioni di ricerca e tutte le API non autorizzate |
| RESEARCH_WRITER | Reader + creazione missioni, commit atomici di osservazioni/proposte e pause/riprese | Trading, admin, auth dashboard, configurazione, marker del ledger, import/export massivi, mutazioni manuali arbitrarie e dati fuori scope |

Le letture possono creare **ricevute di audit server-side**; il reader non può scrivere osservazioni o avanzare checkpoint. Token più cookie admin non aumentano i privilegi del token. La guardia Chart originale resta obbligatoria: il grant è un sottoinsieme, non una nuova autorizzazione sui prezzi. Anche coordinate e riferimenti derivati vengono verificati. Assegnare sessioni dedicate alla ricerca, senza note private non pertinenti.

## Contratto aggiuntivo

| Metodo / path | Scopo |
| --- | --- |
| POST /api/chart/research/missions | Crea missione idempotente: session_id assegnata, dataset/versione, from_t/to_t allineati H4, approccio, context_seconds, request_key |
| GET /api/chart/research/missions | Elenco delle missioni autorizzate |
| GET /api/chart/research/missions/{id} | Stato, checkpoint, core completato/pendente, osservazioni e errori; before_unit per pagine precedenti |
| POST /api/chart/research/missions/{id}/commits | Osservazioni + proiezioni Geometry/Discovery + checkpoint + ricevuta idempotente in un'unica transazione |
| PUT /api/chart/research/missions/{id}/state | PAUSED/RUNNING con expected_revision e request_key |

Le chiamate GET esistenti a `/api/chart/ohlc` e alla sessione geometrica possono portare `X-Nexus-Research-Mission`. Il server conserva gli input esatti e restituisce `research_input_receipt` con ID e SHA-256. Il client non scrive gli hash autorevoli. Nessun nuovo endpoint di prezzi e nessuna lettura diretta del dataset dal client.

Approcci immutabili: RETROSPECTIVE_REVERSE e RETROSPECTIVE_FORWARD. Entrambi sono retrospettivi: `before` è un cursore sui timestamp delle barre, **non un cutoff causale**. Non forniscono replay senza futuro né validazione predittiva.

Ogni unità ha core di 4 ore e halo configurabile, separati nel conteggio. Il commit richiede ricevute H4/H1/M30/M15/M5/M1 e geometria, verifica la copertura dei bordi del core e conserva qualità, hash, riferimenti revisionati, actor e modello dichiarato (`NOT_ATTESTED` se non attestabile). Non dimostra che ogni fenomeno nel core sia stato riconosciuto. GAP/PARTIAL e contesto ai bordi restano dichiarati.

Osservazioni tipizzate, ipotesi e NO_OBSERVATION non richiedono pivot inventati. Le proiezioni riusano GeometryStore/DiscoveryStore, con autore dell'agente e origine AGENT_PROPOSAL per le geometrie. L'import conserva tale origine ma non autentica l'autore importato. Tutti i risultati restano NOT_VALIDATED. Le scale MAJOR/INTERMEDIATE/MINOR sono indipendenti dai TF.

La transazione condivisa evita `executescript`/commit impliciti nelle librerie prese in prestito. Un errore o una revoca rilevata prima del commit annulla note, geometrie, eventi e checkpoint. Stessa request_key e stesso corpo → stessa ricevuta; corpo diverso → 409. Due writer concorrenti sullo stesso checkpoint non avanzano entrambi.

## Client e operatività

`server/chart_research_client.py` richiede solo Python standard. HTTPS fuori loopback, nessun redirect o proxy implicito, timeout, retry limitati, cursori monotoni e budget. `context()` carica i sei TF, geometrie persistenti e fino a tre missioni correlate recenti; storico ulteriore resta recuperabile via API. `run()` richiede un **vero callback dell'agente** e max_units 1..20. Non contiene un modello finto, una strategia o una chiamata a pagamento.

`geometry_envelope_overlaps` seleziona finestre candidate per livelli, diagonali e zone. Un overlap OHLC non prova contatto tick, ordine intrabar o opportunità indipendenti. Non è un segnale di trading. Il client restituisce tutti i candidati della finestra; la stampa diagnostica può limitarne i campioni.

Il controller di verifica `tools/research_host.py` usa solo loopback, credenziali effimere, nuovi database e job esterni disabilitati. Non è un comando di deploy. I file privati generati sono esterni al repository e non fanno parte della patch. `tools/research_demo.py` collega gli strumenti di Codex alle API e accetta note esplicitamente fornite dall'agente: non le genera simulando un'AI.

## Limiti e gate

Grant massimo 24h, verifica eseguita con grant 1h. Il client non rinnova privilegi da solo: la consegna/rinnovo dei segreti richiede il controller di integrazione autorizzato lato servizio. Nessun intervento ordinario sul PC è necessario al protocollo, ma questo laboratorio non installa un servizio permanente o una rotazione automatica.

Storage: 100 missioni/owner, massimo 366 giorni per missione, receipt limit 20.000/missione, corpo 256 KiB, risposte 8 MiB. Coverage paginata a 10 unità, osservazioni a 100 per risposta. Geometrie/sessioni conservano i limiti originali. Le campagne più estese vanno suddivise, senza mescolare versioni; limiti raggiunti producono errore, non completamento silenzioso.

**Gate di recovery residuo:** le revoche persistono ai restart normali e lo store mancante/guasto chiude gli accessi. Un restore di una vecchia copia dello stesso SQLite può perdere revoche; questo codice non dimostra continuità anti-rollback. Prima di esposizione remota servono l'autorità esterna/invalidazione e il piano di recovery approvati, oltre alla review indipendente. Nessun PASS di produzione deriva dalla prova locale.

Nessun ordine, comando MT5, mutazione Jarvis, merge o deployment è autorizzato da questa implementazione.
