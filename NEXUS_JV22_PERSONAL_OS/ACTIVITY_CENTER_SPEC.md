# Activity Center

Schermata `MISSING`. La fonte è il ledger `NEXUS_EVENT_V1` più il pacchetto risultato, non la memoria del modello.

Righe distinte:

| Riga | Fonte |
|---|---|
| Azione eseguita | Evento di ledger e file nel pacchetto `files_changed`, se il verifier li ha visti |
| Proposta non eseguita | Testo del worker rimasto senza transizione |
| Simulazione | `run_id` sotto `%TEMP%`, come JV-20 |
| Report | Artefatti di `task_handoff.py` o riepilogo redatto |
| Modifica | Diff o hash, non il racconto |
| Errore | `TASK_BLOCKED` e la classificazione, per esempio orfano |
| Agenti | `assigned_agent` del sidecar |
| Autorizzazioni usate | Copia del sidecar al momento del claim |
| Costo | Cifra osservata. Se il fornitore non la dà, `UNKNOWN`, mai zero per convenzione |

Il JV-20 comparirebbe come simulazione: worker, verifier `3.0`, reviewer non indipendente, decisione utente vuota, notifica locale non inviata.

Il centro non esegue le proposte che mostra.
