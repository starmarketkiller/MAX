# Percorsi utente

Nessun percorso esterno è stato eseguito. La colonna «Questa notte» è l’unica che entra nel 10% del rapporto.

| Domanda | Risposta da questo PC | Questa notte |
|---|---|---|
| Avviare Jarvis da Windows senza terminale | No. Non c’è un collegamento a Jarvis. C’è `Ollama.lnk` | Non passata |
| Scrivere in linguaggio naturale | Sì, da Python verso il gateway locale. Il PONG delle 01:33:21 ha impiegato 56 359 ms | Passata per il CLI. Non per una finestra |
| Parlare al microfono | Nessun componente | Non passata |
| Ricevere voce | Nessun componente | Non passata |
| Chiedere lo stato di NEXUS | La skill c’è. La coda non c’è. La chat di prova non ha fatto la domanda | Non passata |
| Impostare un promemoria | Nessuno scheduler | Non passata |
| Consultare lo storico | Il ledger e il `ConversationStore` sono locali. Nessuna schermata | Non passata |
| Vedere gli agenti in esecuzione | Il dispatcher di produzione è spento. Nessuna UI | Non passata |
| Notifica a task conclusa | Il motore sa scrivere nel ledger o chiamare Telegram. Non è stato chiamato | Non passata |

Ripetere il PONG, senza stampare token:

```
PYTHONPATH=server
python -c "from pathlib import Path; from jarvis_v1.local_chat_cli import load_local_gateway_env, run_turn; load_local_gateway_env(); print(run_turn('Rispondi con la sola parola PONG.', timeout=90, diag_path=Path(r'%TEMP%\nexus-jv22-chat-diag.jsonl'))['diag'])"
```

Il diagnosta non contiene il testo. Un `ok` falso con `GATEWAY_CONNECT_ERROR` o `OLLAMA_UNREACHABLE` è un fallimento del canale, non una risposta vuota da interpretare.
