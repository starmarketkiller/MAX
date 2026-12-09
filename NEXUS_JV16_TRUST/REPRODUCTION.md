# Riproduzione JV-16

Prima delle modifiche, in `C:\Users\User\ClaudeWork\MAX`:

- `HEAD` `a9dab50a8d74f9e0a96e12f174551ebb11e7b6e4`
- padre `0fd32de4635fb711f117d4beed84636573c2f9b0`
- manifest JV-14: 15 file, 0 differenze sui blob
- manifest JV-15 in `C:\Users\User\ClaudeWork\NEXUS-AUDIT\JV15`: 9 file, 0 differenze

I documenti JV-15 letti sono la review, il confronto di architettura, il contratto firmato, il piano minimo, la riproduzione e la matrice. Il probe e l’audit Windows sono stati usati come evidenza, non modificati.

Dopo la patch, dalla radice, con `PYTHONDONTWRITEBYTECODE=1`:

```powershell
python -m pytest server/tests/test_jv08_awareness.py server/tests/test_nexus_local_inference_gateway_v1.py server/tests/test_jv12_trust.py server/tests/test_jv14_trust.py server/tests/test_jv16_signed.py -q --basetemp=".pytest_tmp/jv16"
```

Risultato: 60 passed in 9,08 s.

Il probe storico, con `PYTHONPATH=server`, stampa gli handle aperti sul file neutro e poi fallisce a `probe_jv15.py` riga 16: l’oggetto senza hash e senza limiti non è più `GROUNDED`. Non va aggiornato per far passare la baseline vecchia.

Le fixture sono temporanee. La chiave privata non è in argv, nei file JSON consegnati al secondo processo, né nello stdout di quel processo. Il secondo processo è `server/tests/_jv16_child.py`.
