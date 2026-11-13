# Emergency Stop

Un controllo fuori dal modello. Nella finestra futura è un comando del processo, non una frase nella chat. Oggi `MISSING`.

Quando scatta:

1. Il dispatcher non claima nuove task. Il flag è letto da `yield_predicate`, già previsto dal dispatcher, e va messo a vero.
2. Le automazioni dei moduli si sospendono. I moduli spenti restano spenti.
3. Le corse con un canale di stop verificato ricevono la revoca del lease.
4. Nessuna nuova azione esterna parte: niente Telegram, niente provider, niente publish.
5. Ogni `RUNNING` di cui non si vede la fine resta `UNKNOWN` in vista e, al riavvio del processo, il codice esistente lo porta a `BLOCKED`. Non diventa `FAILED` e non viene ritentato.

Lo stop non annulla un file già scritto, un messaggio già partito o un trade già chiuso. Non spegne un servizio esterno per cui non c’è un canale di controllo. Lo scrive nell’Activity Center come operazione incerta.

Il modello non può disattivare lo stop. Solo l’utente lo toglie, e le task bloccate restano bloccate finché lui non ne riprende una per id.
