# Regressioni JV-14

Comando, dalla radice del repository:

`python -m pytest server/tests/test_jv08_awareness.py server/tests/test_nexus_local_inference_gateway_v1.py server/tests/test_jv12_trust.py server/tests/test_jv14_trust.py -q --basetemp=".pytest_tmp/jv14"`

**54 passed** in 7,93 s, 12 novembre 2026 (Europe/Rome).

I 50 test di JV-12 sono i primi tre file. Le attese che premiavano un registro scritto dal processo di test ora richiedono `AUTHORITY_NOT_SEPARATED` e `selected` vuoto. Quattro test nuovi stanno in `server/tests/test_jv14_trust.py`.

| Confine | Esito |
|---|---|
| Gateway `LocalBridge/nexus_local_inference_gateway.py` | assente dal diff. `CHAT_READ_TIMEOUT_SECONDS` resta 90 |
| Sessioni | il test di isolamento passa. Un’altra sessione non legge il pacchetto |
| Skill | sola lettura. `skills.py` non scrive il registro |
| Export revisione 2 | `capabilities` vuote, `missions.read` false, scope `status-readonly` |
| Capability operative | nessuna route aggiunta. Il gateway resta health, interpret e chat |
| Control Center | nessuno schema e nessun chiamante SPA modificati |
| Percorsi arbitrari | `../LocalBridge/.env` è rifiutato |

Il diff di questa missione è `authority.py`, `skills.py`, `grounding.py` e i test. Trading, Render e i rapporti CC reali non sono nel diff.
