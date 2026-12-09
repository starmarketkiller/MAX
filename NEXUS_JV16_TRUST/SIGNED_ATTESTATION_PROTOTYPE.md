# Prototipo di attestazione firmata

Algoritmo: Ed25519, RFC 8032, tramite `cryptography` 50.0.2. La firma è sui byte canonici del payload: UTF-8, chiavi ordinate, senza spazi, chiavi duplicate rifiutate. Un hash SHA-256 del rapporto sta dentro il payload firmato e non sostituisce la firma.

Il firmatario è `attestation_authority.py`. Il verificatore è `signed_attestation.py`. `skills.py` e `grounding.py` non importano il firmatario. Le chiavi nascono in memoria durante i test e non sono scritte nel repository. Non esiste una chiave privata definitiva.

## Campi firmati di un rapporto

`schema_version` 1, `kind` `report_attestation`, `authority_id`, `key_id`, `attestation_id`, `mission_id`, `revision`, `content_sha256`, `state`, `issued_at`, `sequence`.

La revoca, la rotazione e il checkpoint sono payload distinti, con lo stesso algoritmo. La revoca cita `target_attestation_id` e il digest del rapporto. La rotazione porta `new_key_id` e la chiave pubblica nuova, ed è firmata dalla chiave ancora attiva. Il checkpoint porta `stream_id`, la sequenza, i binding e le revoche.

## Flusso

1. Il produttore scrive i byte del rapporto sintetico.
2. Il revisore è rappresentato dalla decisione che entra nel manifest: stato, missione, revisione.
3. L’autorità di test firma il checkpoint e poi il manifest. Solo questo passaggio possiede la chiave privata.
4. Jarvis chiama `verify_report` con la chiave pubblica già presente nella radice.
5. Jarvis calcola SHA-256 sui byte appena letti e lo confronta con `content_sha256`.

Una chiave assente è `UNKNOWN_KEY`. Una chiave ritirata è `KEY_REVOKED`. Senza checkpoint il rapporto valido resta `NO_BASELINE`. Il secondo processo di test riceve solo la cache pubblica, il checkpoint e la busta: stampa `ACCEPTED` e, sulla chiave che genera da solo, `UNKNOWN_KEY`.

## Attivazione

`load_trust_file` non installa un file di questo account. `get_mission_report` continua a rifiutare il registro scrivibile. I rapporti in `NEXUS_CC00_DISCOVERY` e `NEXUS_CC01_INTEGRATION` non sono stati firmati.
