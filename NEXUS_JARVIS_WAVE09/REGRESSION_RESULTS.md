# Regressioni

14 novembre 2026.

| Suite | Esito |
|---|---|
| `test_jv_wave09_desktop.py` e `test_jv_wave08_pilot.py` | 16 passed |
| `test_jv23_desktop_v1.py`, `test_jv25_chat_path.py`, `test_jv_wave07.py`, `test_jv_mobile_v1.py` | 45 passed |

`window.py` e la sessione del client attivo non sono stati modificati. I test della wave 09 non aprono la porta del gateway. La cronologia del client non è stata letta né scritta: il candidato non ha quel percorso, e un file sentinella è rimasto invariato.
