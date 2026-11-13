# Architettura dei moduli

Un processo Jarvis sul PC. I moduli sono pacchetti chiamati da quel processo, non dieci servizi.

```
finestra e, più avanti, canale telefono autenticato
        |
     Jarvis V1  (gateway di schema, chat CLI, awareness)
        |
     moduli A–J, ciascuno con un interruttore
        |
     memorie JV-21          coda, ledger, dispatcher esistenti
        |
     Ollama via gateway locale già presente
```

Il gateway `LocalBridge/nexus_local_inference_gateway.py` resta l’unica porta verso Ollama. I moduli non aprono una seconda connessione al modello.

L’area E non ha un proprio orchestratore. Crea un `TASK_MANIFEST_V1` e un sidecar JV-19. Il dispatcher, quando sarà acceso, è `DurableQueueDispatcher`. Fino al sì che lo accende, l’area E legge e spiega.

La memoria di sessione resta `ConversationStore`. La memoria personale, di progetto ed episodica resta il progetto JV-21, in un file fuori dal repo pubblico.

Un modulo spento non riceve contesto. Un modulo acceso riceve solo gli id che il suo permesso elenca.

Non si aggiungono Render, tunnel o un bus nuovo. Il piano desktop già scritto resta la base della finestra, da realizzare, non da riscrivere come prodotto separato.
