# Matrice delle funzioni

Stato di implementazione, distinto dal punteggio end-to-end del rapporto. `TESTED` qui significa un test automatico nel checkout, non la prova utente di questa notte. `UNVERIFIED` significa che il codice c’è e questa notte non lo ha esercitato.

| Requisito | Stato | Dove | Prova già nel repo | Questa notte |
|---|---|---|---|---|
| 1. Chat | PARTIAL | `server/jarvis_v1/local_chat_cli.py`, `ministral_chat.py`, `LocalBridge/nexus_local_inference_gateway.py` | `server/tests/test_jv01_local_chat_spine.py` con gateway mockato. JV-07, 12 novembre, chat reale | Porta 8765 aperta. PONG reale via CLI |
| 2. Finestra | MISSING | Piano in `docs/NEXUS_OPERATIONAL_CORE_DESKTOP_PLAN_V1.md` | Nessuna | Nessuna |
| 3. Avvio e crash | PARTIAL | `TaskQueue.recover_orphaned_running`, `DurableQueueDispatcher.start`, `ConversationStore` | `server/tests/test_orphan_recovery_v1.py`, `test_jarvis_unified_conversation_recovery_v1.py` | Solo `Ollama.lnk` in Esecuzione automatica. Jarvis assente |
| 4. Voce | MISSING | Nessun file in `jarvis_v1` | Nessuna | Nessuna |
| 5. Stato NEXUS | PARTIAL | `server/jarvis_v1/awareness/skills.py` | `server/tests/test_jv08_awareness.py` | Coda assente, quindi `QUEUE_ABSENT` se la skill fosse chiamata. Non chiamata via chat |
| 6. Memoria | PARTIAL | `conversation_store.py`: campi operativi e TTL di 24 ore. Non è memoria personale | Test di conversazione e recovery | Non riaperto dopo reboot |
| 7. Notifiche | PARTIAL | `notifications.py`: sotto `IMPORTANT` resta nel ledger; altrimenti Telegram | Nessun test di promemoria trovato | Nessun invio |
| 7b. Promemoria | MISSING | `service.py` dice che non c’è uno scheduler | Nessuna | Nessuna |
| 8. Dispatcher | PARTIAL | `server/orchestrator_v1/core/dispatcher.py`, ponte `local_agent_bridge.py` | `server/tests/test_durable_queue_dispatcher_v1.py` | Non avviato sul runtime del repo |
| 9. Rapporti | PARTIAL | `task_handoff.py` rende cinque artefatti dal record | `server/tests/test_jarvis_task_ledger_v1.py` | JV-20 ha scritto un riepilogo temporaneo. Nessun relay |
| 10. Sicurezza e collaudo unico | PARTIAL | Gate in `premium_budget_policy.py`, `task_authorization.py`, allow-list del worker libero | Molti test di unità. Nessuno copre i dieci requisiti insieme | Non eseguito |

`free_coding_worker.py` non sceglie il modello e si ferma a 4 file e 80 000 byte. `local_bounded_task_handler.py` oggi non scrive il repository. Sono confini da tenere, non funzioni utente mancanti da sostituire.

Identificativi: `JV-22` non compare nel checkout prima di questa consegna. `JV-20` e `JV-21` erano `REPORT_ABSENT` all’inizio di questa richiesta e sono stati prodotti perché la stessa richiesta li autorizzava. La loro assenza precedente non significa che fossero falliti.
