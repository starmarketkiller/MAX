# JV-14 — Attestazione e risposta ancorata

**Osservazione:** 12 novembre 2026, 17:50 (Europe/Rome). Il timestamp nel fallback è `2026-11-12T16:50:48+00:00`.
**Base:** `0fd32de` sul branch `cursor/jv12-attested-reports-fallback-1242`.
**Branch di lavoro:** `cursor/jv14-trusted-attestation-1242`.
**Workspace:** `C:\Users\User\ClaudeWork\MAX`. Nessun push, merge, deploy. Nessuna attestazione scritta per i rapporti CC reali.

# NEEDS_AUTHORITY_SEPARATION

Avanzamento: **81%**.

I due comportamenti bloccanti di JV-13 non passano più. Un registro scritto dallo stesso processo non produce `AVAILABLE`. Un JSON troncato, una frase libera o uno stato inventato non diventano la risposta. Il gateway, le sessioni, l’export revisione 2 e il budget di 90 secondi restano quelli di prima.

L’autorità separata non esiste su questo PC. Il processo che legge è `DESKTOP-JNFS6CC\User`. Quell’account ha il controllo completo sulla cartella del registro e, con un token elevato, anche il gruppo Administrators. Una cartella diversa non cambia questo fatto. Il verdetto si ferma qui.

## Cosa cambia

1. `registry_control` confronta il token corrente, il proprietario del file e le ACE di permesso, inclusi i gruppi presenti solo per il diniego. Se il token può scrivere, cancellare o cambiare il DACL, se è il proprietario, o se condivide un SID con un’ACE di modifica, il registro non è autorevole. Il codice restituito è `AUTHORITY_NOT_SEPARATED`. Un file illeggibile sul piano della sicurezza è `AUTHORITY_UNVERIFIED`. Non c’è una chiave di firma fuori da questo token: anche un file che superasse il controllo del sistema operativo resterebbe `ATTESTATION_KEY_ABSENT`. `AVAILABLE` da registro non viene emesso.
2. La risposta del modello è accettata solo se è un unico oggetto JSON completo, con `state`, `source` e `observed_at` uguali al pacchetto, e con missione, revisione, hash e limiti che non escono dai dati attestati. Una frase libera non è una dichiarazione operativa. Se il controllo fallisce, la risposta è il fallback deterministico. La denylist resta un controllo in più, non la prova di fedeltà.

## Prova locale

Ollama `0.40.13`, `ministral-3:3b`, fixture sintetiche, tetto 75 secondi dentro il budget di 90. Durata 20,88 secondi. Il pacchetto è `LAST_KNOWN` con limite `AUTHORITY_NOT_SEPARATED`, anche se il registro sintetico dice `mission_id` `SELF`. La validazione è `NOT_JSON`. Il fallback è:

`Stato LAST_KNOWN. Fonte control-center. Letto 2026-11-12T16:50:48+00:00. Hash 3c1fe4e6e5fa. Hash 60ec02c56482. Limiti: AUTHORITY_NOT_SEPARATED.`

`OrderSend`, `FORGED` e `SELF` sono assenti.

## Test

`python -m pytest server/tests/test_jv08_awareness.py server/tests/test_nexus_local_inference_gateway_v1.py server/tests/test_jv12_trust.py server/tests/test_jv14_trust.py -q --basetemp=".pytest_tmp/jv14"`

**54 passed** in 7,93 s. I 50 test precedenti sono in quella suite. Quattro test nuovi coprono l’auto-attestazione, il riavvio del processo, l’hash contraffatto, il JSON troncato, i campi mancanti, lo stato inventato, la missione falsa e il JSON che coincide col pacchetto.

## Limiti

- Nessun principale Windows distinto possiede il registro. Il controllo documenta la condivisione dei privilegi e rifiuta l’attestazione. Non crea un’autorità.
- `SEPARATED` non è raggiungibile in questo build: manca un verificatore la cui chiave privata questo token non può leggere.
- I rapporti CC reali restano senza registro autorevole.
- Una frase libera del modello, anche se prudente, non viene mostrata. La risposta operativa è il fallback.

## Prossimi tre passi

1. Un principale diverso da `User` deve possedere il registro e la chiave di firma. Questo token deve poter leggere senza scrivere, cancellare o cambiare il DACL, e senza un’ACE di modifica via Administrators.
2. Revisione indipendente di `cursor/jv14-trusted-attestation-1242`, senza merge.
3. Lasciare il budget di chat a 90 secondi. L’unica risposta di modello accettata è il JSON che riproduce il pacchetto.
