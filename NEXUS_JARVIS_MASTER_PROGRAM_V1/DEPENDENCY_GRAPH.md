# Dipendenze

```text
JV-20 pilota sintetico
        |
        v
JV-26 piano di isolamento -----> JV-27 adattatore su fixture -----> JV-28 protocollo
                                        |
JV-21 memoria -----------------> JV-29 ciclo sintetico
                                        |
permessi e storico ------------> JV-30 attività
                                        |
JV-24R patch + JV-24S collaudo -> finestra con identità verificata dal proprietario
                                        |
JV-25 tempi, senza cambiare il gateway durante JV-24S
                                        |
JV-31 voce, solo progetto
                                        |
tutto ciò che è stato dimostrato -> JV-33 percentuale
```

JV-27 non parte da un worker reale. Parte dalle fixture di JV-20 e dal piano JV-26. JV-28 non parte prima del contratto JV-27. JV-29 non importa il profilo reale. JV-30 non accende le notifiche di Windows. JV-33 non conta una simulazione come criterio end-to-end.

File già toccati da JV-24R, da non modificare in parallelo senza un gate: `LocalBridge/nexus_local_inference_gateway.py`, `server/jarvis_v1/ministral_chat.py`, `server/jarvis_v1/desktop/session.py`.
