# JV-16 — Prototipo di attestazione firmata

**Osservazione:** 12 novembre 2026, 18:28 (Europe/Rome).
**Base:** `a9dab50` sul branch `cursor/jv14-trusted-attestation-1242`. Padre `0fd32de`.
**Branch:** `cursor/jv16-signed-attestation-1242`.
**Review letta:** `C:\Users\User\ClaudeWork\NEXUS-AUDIT\JV15`, manifest 9/9. Manifest JV-14 15/15. Nessun push, merge o deploy.

# NEEDS_AUTHORITY_SEPARATION

Avanzamento: **82%**.

Jarvis può verificare, su fixture sintetiche, un manifest firmato con Ed25519 (RFC 8032, libreria `cryptography` 50.0.2 già presente). La firma copre missione, revisione, digest SHA-256, `schema_version`, autorità, stato, timestamp, `key_id` e `attestation_id`. Il verificatore confronta il digest firmato con i byte letti. Non ha una funzione di firma e i moduli di lettura non importano il firmatario.

La separazione della chiave privata resta **AUTHORITY_SEPARATION_UNVERIFIED**. Il gate anti-rollback **non è superato**. Nessun rapporto CC reale è stato attestato. Il gateway, `ministral-3:3b`, il budget di 90 secondi, le sessioni, le skill in sola lettura e l’export revisione 2 restano quelli di JV-14.

## Cosa dimostra il prototipo

1. Una firma valida, dopo un checkpoint, dà `ACCEPTED`. La stessa busta una seconda volta è `IDEMPOTENT`.
2. Una firma alterata è `SIGNATURE_INVALID`. Un byte aggiunto al rapporto è `DIGEST_MISMATCH`.
3. La chiave pubblica sostituita rende invalida la firma precedente. Se l’oggetto di fiducia in memoria viene sostituito e la nuova chiave rifirma, la verifica segue quella chiave: per questo un file di fiducia su disco non viene installato.
4. Una revoca firmata fa rispondere `REVOKED` alla busta originale. Una sequenza più bassa, con il watermark tenuto, è `ROLLBACK`. La stessa missione e revisione con un altro digest è `CONFLICT`.
5. La rotazione ritira `key-1` e accetta `key-2`. Dopo il restart della cache il watermark e la chiave ritirata restano. Un checkpoint firmato più vecchio, consegnato a una radice vuota, viene accettato: è il buco che impedisce di dichiarare superato l’anti-rollback.
6. Il JSON con chiave duplicata, hash omesso, limiti omessi, stato inventato o missione falsa va nel fallback. Il probe JV-15, rimasto invariato, non ottiene più `GROUNDED` sull’oggetto incompleto.

## Limiti

- Questo token apre in scrittura, cancellazione e `WRITE_DAC` un file che possiede. `load_trust_file` risponde `AUTHORITY_SEPARATION_UNVERIFIED`. `anti_rollback_gate` risponde `ANTI_ROLLBACK_UNVERIFIED`.
- Lo stesso account può importare il modulo che firma. Due processi con lo stesso utente non sono un’autorità distinta.
- La cache esportata non è un checkpoint firmato. Senza watermark, una baseline firmata vecchia viene accettata.
- Il percorso `get_mission_report` non consuma le buste firmate. Un registro scritto dal processo non diventa `AVAILABLE`.

## Prossimi tre passi

1. Il proprietario sceglie un custode della chiave privata fuori da questo token e un checkpoint che questo account non può riscrivere.
2. Un revisore che non ha scritto questa patch riesegue i 60 test e il probe JV-15.
3. Non collegare il registro firmato al gateway o al Control Center finché la separazione non è dimostrata.
