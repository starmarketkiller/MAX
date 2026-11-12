# Consegna della review JV-16

Il candidato è `fc6d1656884a19d93263b1e221a49cf5eeecdacc` sul branch `cursor/jv16-signed-attestation-1242`. Il padre è `a9dab50`. La review JV-17 sta sul PC Windows in `C:\Users\User\ClaudeWork\NEXUS-AUDIT\JV17` e non è nel repository. Il probe è `C:\Users\User\ClaudeWork\NEXUS-AUDIT\JV17\probe_jv17.py`.

Grok Bot non ha partecipato all'implementazione di `fc6d165`. Può essere un revisore aggiuntivo solo dopo che la ricognizione ha mostrato terminale, Python e Git, e dopo che l'operatore ha escluso `vault/` dal materiale. Due Bot dello stesso account non contano come due revisori: condividono il computer.

La review non è eseguita finché un agente distinto non lancia davvero i controlli e restituisce l'output. Questa consegna non la segna come fatta.

## Controlli, quando sarà il momento

Sul clone isolato, con `PYTHONDONTWRITEBYTECODE=1` e una directory temporanea di pytest:

```powershell
python -m pytest server/tests/test_jv08_awareness.py server/tests/test_nexus_local_inference_gateway_v1.py server/tests/test_jv12_trust.py server/tests/test_jv14_trust.py server/tests/test_jv16_signed.py -q --basetemp="$env:TEMP\jv16-review"
```

Poi, con `PYTHONPATH` che include `server` e `server/tests`:

```powershell
python probe_jv17.py
```

Il revisore confronta `NEXUS_JV16_TRUST/MANIFEST_SHA256.txt` con i byte che ha davvero letto e dichiara se il checkout è LF o CRLF. Ripete firma valida, firma alterata, digest diverso, chiave sconosciuta, revoca, replay, rollback con watermark e perdita del checkpoint. Ripete JSON duplicato, troncato, hash omessi, limiti omessi, stato inventato e fallback.

Il rapporto che torna nomina il commit, la durata, il numero di test passati e i codici del probe. Non include chiavi, token o note del Vault. Il merge non fa parte della review.
