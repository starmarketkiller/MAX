# Riproduzione JV-14

Partenza: commit `0fd32de`. Prima della patch, il riproducente JV-13 otteneva `AVAILABLE` e `mission_id` `SELF` scrivendo il registro, e teneva il JSON troncato con `model_grounded` true.

Dopo la patch, nello stesso tipo di albero sintetico:

- `registry_control` sul file creato dal processo è `AUTHORITY_NOT_SEPARATED`.
- `get_mission_report(..., "LATEST_CC")` ha `selected` vuoto e il limite `AUTHORITY_NOT_SEPARATED`. Lo stato non è `AVAILABLE`.
- Un secondo processo Python, con lo stesso `PYTHONPATH`, stampa di nuovo `AUTHORITY_NOT_SEPARATED`. È il test `test_same_process_cannot_self_attest`.
- Un hash `b` * 64 contro byte il cui digest è `a` * 64 non produce `provenance` `attested`.
- `{not-json` in `parse_registry_text` è `REGISTRY_UNREADABLE`. Sul disco, lo stesso testo è prima di tutto un file alterabile, quindi il percorso integrato risponde `AUTHORITY_NOT_SEPARATED` e non legge i record come autorità.
- Due file con la stessa revisione dichiarata e corpi diversi restano `CONFLICT`, senza un vincitore. Il registro non viene usato per scegliere.
- Le cinque risposte non verificate del test `test_truncated_and_unverified_replies_use_the_fallback` finiscono nel fallback, con stato, fonte, timestamp, hash e limiti.
- La prova `ministral-3:3b` è in `evidence_local_model.json`: 20,88 secondi, validazione `NOT_JSON`, fallback usato, `SELF` assente.

I file sotto `C:\Users\User\ClaudeWork\NEXUS-AUDIT\JV13` non sono stati modificati. Quel riproducente si aspetta ancora il difetto precedente.
