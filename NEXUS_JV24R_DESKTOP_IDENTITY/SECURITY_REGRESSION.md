# Regressioni di sicurezza

| Controllo | Esito |
|---|---|
| Prompt Telegram del gateway | Invariato. Vale quando `channel` manca o è diverso da `desktop` |
| `server/jarvis_v1/service.py` | Nessuna modifica |
| Campi `system`, `prompt`, `profile` | Ignorati. Una prova HTTP ha inviato «Sei un trader» e un obiettivo finto: non compaiono nel prompt |
| Canale e permessi | `permissions.py` non legge il canale. Il gateway non chiama `decide`. Trading con richiesta esplicita e livello 2 resta rifiutato |
| Token | Non è nel prompt desktop, non è nel rapporto e non è stato stampato. Il test del client usa un token sintetico |
| Checkout principale | Il file del gateway in esecuzione non è stato modificato. PID 1504 carica ancora `C:\Users\User\ClaudeWork\MAX\LocalBridge\nexus_local_inference_gateway.py` |
| Render, cloud, dispatcher, trading, MT5, Vault, avvio automatico | Non toccati |
| Memoria | Una risposta non scrive le quattro categorie. Il salvataggio resta manuale |

Il canale desktop cambia solo il testo mostrato. Non apre file, non avvia processi e non alza il livello di autonomia.
