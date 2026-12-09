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

JV-25 candidato -----> JV-34 streaming e chiusura sul processo 8766
                              |
                              +-----> attivazione 8765, solo con un sì nuovo

JV-26 piano -----> JV-35 lettura account / VM / ACL
                         |
                         +-----> account e ACL, solo con un sì nuovo
                         |
                         v
                    JV-37 worker reale, chiuso finché il confine non è dimostrato

JV-27 / JV-28 -----> JV-36 claim concorrente su fixture
                         |
                         +-----> TaskQueue di produzione, solo con un gate dedicato
```

JV-27 non parte da un worker reale. Parte dalle fixture di JV-20 e dal piano JV-26. JV-28 non parte prima del contratto JV-27. JV-29 non importa il profilo reale. JV-30 non accende le notifiche di Windows. JV-33 non conta una simulazione come criterio end-to-end. JV-34 non autorizza la sostituzione del PID 7532. JV-36 non modifica la coda di produzione. JV-37 non parte prima della prova negativa di JV-35. JV-38 è quel sì, ancora assente. JV-39 precede l'account. JV-40 resta sulla coda temporanea finché JV-39 non ha i rifiuti misurati sotto l'account nuovo.

File già toccati da JV-24R, da non modificare in parallelo senza un gate: `LocalBridge/nexus_local_inference_gateway.py`, `server/jarvis_v1/ministral_chat.py`, `server/jarvis_v1/desktop/session.py`. Wave 03 ha modificato `session.py` e `window.py` solo nel worktree `MAX-wave01`. Le copie caricate dal PID 7532, in `MAX-jv23`, sono rimaste invariate.
