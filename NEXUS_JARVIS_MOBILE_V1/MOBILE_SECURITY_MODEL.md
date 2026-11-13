# Modello di sicurezza

14 novembre 2026, Europe/Rome. Nessun accesso remoto è stato acceso.

## Confini

- La pagina e l'API non aprono `127.0.0.1:8765`.
- `issue_session` rifiuta un token uguale a `NEXUS_BRIDGE_TOKEN`.
- Il bundle della pagina non contiene token, query di credenziali, né il numero di porta del gateway.
- Il server di anteprima accetta solo `127.0.0.1`. Un altro host solleva `LOOPBACK_ONLY`.
- GET con query string, con `..`, con `8765` o con `vault` nel percorso risponde 404 e non scrive il percorso nel log: `log_message` è vuoto.
- POST, PUT e DELETE rispondono 405 `READ_ONLY`.
- GET `/approve` risponde 404. Il controllo «Proposta non eseguibile» è disabilitato e il gestore del click non invia nulla.
- La sessione dura 15 minuti, è revocabile, appartiene al soggetto `owner` e rifiuta `worker: true`.
- Il log diagnostico di `read_feed` tiene id, stato, fonte ed evidenza. Non tiene titolo, sintesi, riferimento o token.
- Il service worker memorizza solo la shell statica. Non memorizza `synthetic_feed.json` e ignora le richieste che non sono GET della stessa origine.
- Render Control Center non è stato chiamato.

## Identità

Il proprietario e il worker sono campi distinti della sessione. Un worker non legge il feed. Il prototipo non crea un account e non riusa l'identità del processo desktop.

## Cosa resta fuori

Notifiche push, schermata di blocco del telefono, cache cifrata del dispositivo, mTLS, VPN. Sono nel gate successivo, non in questo codice.
