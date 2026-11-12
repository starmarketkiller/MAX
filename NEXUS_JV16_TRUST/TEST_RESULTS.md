# Risultati dei test JV-16

Comando, dalla radice del repository, 12 novembre 2026, 18:28 (Europe/Rome):

`python -m pytest server/tests/test_jv08_awareness.py server/tests/test_nexus_local_inference_gateway_v1.py server/tests/test_jv12_trust.py server/tests/test_jv14_trust.py server/tests/test_jv16_signed.py -q --basetemp=".pytest_tmp/jv16"`

**60 passed** in 9,08 s. I quattro file di JV-14 sono 54 test. I sei test nuovi coprono le dodici prove richieste. Il test di accettazione JV-14 ora esige anche hash e limiti.

| Prova | Esito |
|---|---|
| Firma valida e campi del manifest | `ACCEPTED` |
| Firma contraffatta | `SIGNATURE_INVALID` |
| Rapporto modificato | `DIGEST_MISMATCH` |
| Chiave pubblica sostituita sulla firma originale | `SIGNATURE_INVALID` |
| Manifest revocato | `REVOKED` |
| Replay della stessa busta e dello stesso checkpoint | `IDEMPOTENT` |
| Rollback con watermark tenuto | `ROLLBACK` |
| Rotazione della chiave | `key-2` accettata, `key-1` `KEY_REVOKED` |
| Restart della cache | watermark conservato, sequenza bassa rifiutata |
| JSON con chiave duplicata | `DUPLICATE_KEY`, fallback |
| Hash o limiti omessi | `HASH_MISSING`, `LIMITS_MISSING` |
| Auto-attestazione | `UNKNOWN_KEY`; file di fiducia non installato; rapporto non `AVAILABLE` |

Il gateway `LocalBridge/nexus_local_inference_gateway.py` non è nel diff. Il budget di lettura resta 90 secondi. Le sessioni isolate, le skill in sola lettura, l’export revisione 2 e l’assenza di capability operative restano coperti dalla suite precedente. Nessuna route verso il Control Center è stata aggiunta.

Il probe storico JV-15 è stato eseguito senza modifiche e si è fermato sull’asserzione dell’oggetto incompleto. È il comportamento atteso dopo la correzione.
