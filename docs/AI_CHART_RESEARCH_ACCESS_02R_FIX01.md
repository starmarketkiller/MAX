# Access 02R-FIX01 — controller sicuro e reader minimo

Base: c801aa059c5aad161a5d851ad716ee53095d52d3. Non attiva feature, endpoint HTTPS o dati remoti. Tutte le API preesistenti restano invariate.

## REV-01

L'operatore non deve più eseguire Python dal codice applicativo. Il Dockerfile installa copie nuove root-owned in /usr/local/lib/nexus-research-security e il launcher /usr/local/sbin/nexus-research-security, fuori da /app. Non vengono cambiati i permessi generali di /app né i servizi operativi.

Il launcher richiede Python -I e UID root. Prima di eseguire un membro verifica se stesso, entrambi i file del bundle e gli antenati: proprietà root, assenza di symlink e di scrivibilità di file/antenati per utenti non privilegiati. Directory sticky root-owned sono accettate soltanto con discendenti root-owned. Legge e compila gli stessi byte verificati tramite file descriptor O_NOFOLLOW, senza import dal search path applicativo. Non è sufficiente fare chown su codice precedentemente non fidato: le copie devono provenire dall'artefatto approvato e verificato.

La guardia runtime usa lo stesso principio prima di caricare il helper Chart da un percorso sibling fisso; il modulo Python omonimo in cwd/PYTHONPATH non viene importato. Riusa poi la policy Chart esistente. La minima duplicazione della verifica stdlib nello stage zero serve a non importare proprio il codice che si sta autenticando.

Il controller non importa chart_research, app o altri moduli applicativi come root. Il backend verifica invece il file chart_research effettivamente caricato, non una copia inutilizzata nel bundle. Il gate di immutabilità del backend resta attivo: l'attuale /app app-owned non diventa automaticamente idoneo alla ricerca remota.

Radice di fiducia dichiarata: interprete/installazione Python fidati, launcher e bundle installati in namespace immutabile da artefatto approvato. Nessun programma può rendere sicura l'esecuzione arbitraria, da root, di uno script app-owned che l'operatore decide di lanciare fuori da questo contratto.

Comandi futuri, solo su host Linux già autorizzato e con autorità idonea:

```text
/usr/local/sbin/nexus-research-security --verify-only
/usr/local/sbin/nexus-research-security --database /data/nexus.db status
/usr/local/sbin/nexus-research-security --database /data/nexus.db reconcile --approval-ref APPROVAZIONE-UNIVOCA
```

verify-only attesta soltanto il codice, non mount, ingresso o recovery. Non usare python /app/chart_research_security.py: è rifiutato. Le operazioni di emissione/revoca tramite API Python fidata non costituiscono un servizio di provisioning remoto; un issuer produttivo deve usare codice immutabile e identità operatore, mai import arbitrari da /app. Nessuna credenziale amministrativa viene consegnata al reader.

## REV-02

admission deve essere una stringa OPEN/CLOSED. List, dict, null, booleani, numeri, enum sconosciuti, chiavi JSON duplicate e costanti non JSON vengono respinti con AuthorityError. L'HTTP boundary restituisce 503 sanificato senza payload protetti. Non sono inventati nuovi stati autorizzativi.

## MINIMUM_MARKET_READER_V1

Profilo opzionale di RESEARCH_READER, TTL massimo 900 secondi, scope dataset/versione/intervalli e sessioni assegnati. Il provisioning fidato esistente accetta profile=MINIMUM_MARKET_READER_V1 e ttl esplicito. Il profilo ordinario preesistente rimane RESEARCH_V1; grant precedenti senza campo profile mantengono quel significato.

Sono ammessi solo GET di catalogo/OHLC, vocabolari, geometrie assegnate e schede evento assegnate. Nove timeframe: M1/M5/M15/M30/H1/H4/D1/W1/MN1. Vietati missioni, checkpoint, scritture, amministrazione, trading, bridge e dataset non assegnati. X-Nexus-Research-Mission è vietato: niente creazione di ricevute di ricerca tramite GET.

Le proiezioni usano il binding SQLite già esistente, con connessione mode=ro e query_only=ON: non eseguono migrazioni o scritture implicite. Schema preparato dall'inizializzatore fidato. I test confrontano lo stato logico completo e tentano una scrittura dal renderer, che deve fallire. Un checkpoint WAL fisico di precedenti writer non equivale a una nuova mutazione di business del reader.

MarketReaderClient riusa il trasporto REST/TLS senza cookie jar/proxy impliciti e limita i metodi a GET. Non è un connettore ChatGPT installato. Il profilo usa ancora l'autorità e il database esistenti: **non offre un fallback che aggiri il recovery gate** e non implementa l'alternativa di credenziali interamente esterne allo SQLite.

## Limiti e Linux

Restore congiunto DB/autorità e uso di vecchio binario con vecchio DB restano non protetti senza ingresso indipendente e ritiro dei processi. Nessun downgrade viene dichiarato sicuro soltanto grazie a questo fix. Autorità persa/incoerente resta fail-closed, riemissione dopo recovery richiede nuova autorizzazione/generazione.

tools/verify_research_bootstrap_linux.py prepara 12 prove native con identità nobody già esistente, subprocess e soli file temporanei sintetici. Non installa utenti, mount o servizi. Va eseguito con python3 -I in un ambiente Linux root già autorizzato e con baseline hash-pinned. Su Windows restituisce NOT_RUN. Non usare simulazioni di os.name per dichiarare Linux verificato. Nessuna attestazione di Render o power loss deriva neppure dal passaggio di quei test del codice.
