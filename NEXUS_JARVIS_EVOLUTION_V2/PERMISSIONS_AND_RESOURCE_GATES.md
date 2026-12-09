# Permessi e risorse

`decide` in `desktop/permissions.py` resta il broker. Il livello effettivo non supera 2. Se l'autonomia non è `CONFIRMED`, il livello scende a 1. Push, merge, deploy, pagamenti, trading, MT5, Vault, dispatcher, agenti reali e credenziali sono sempre negati.

Un'azione locale entra solo se è nella lista esplicita, il livello confermato è 2 e il gesto è esplicito. Lo stop di emergenza blocca tutto tranne la lettura di stato. Il testo del modello non è un input di `decide`.

Questa wave non crea account, non cambia ACL, non installa database e non ferma servizi. Ollama e il gateway sono stati osservati, non governati. Non c'è un pianificatore di CPU, RAM o MetaTester.

Il pilota documentale, se approvato, è un permesso di lettura su percorsi nominati, con durata implicita «questa chiamata» e senza destinatari esterni. Non è un permesso di scrivere, eseguire o allargare l'elenco.
