# Guida per l'operatore

Nessun account nuovo, nessun pagamento e nessuna chiave. Il computer Linux di Grok Bot non è stato raggiunto da questa sessione.

1. Apri l'app Grok Bot sul PC Windows. Non serve un secondo computer.
2. In Settings → Computer → Your computer, imposta l'esecuzione su questo computer su Never allow. Così il Bot non lancia comandi sul PC dove stanno Jarvis e il Vault.
3. Non collegare GitHub con permesso di scrittura. Non incollare token, password o il contenuto di `LocalBridge/.env`.
4. Apri una chat nuova e incolla per intero `GROK_READ_ONLY_DISCOVERY_PROMPT.md`. Se un comando chiede una password o un'approvazione di sudo, annulla.
5. Copia qui solo il testo del rapporto. Controlla che non contenga chiavi o valori di ambiente.
6. Fermati. Le prove T1, T2 e T3 partono solo dopo la lettura di quel rapporto.

Se l'app non mostra un computer, o il piano non include Grok Bot, la ricognizione si ferma. Non si acquista un piano da questa procedura.

Il Vault NEXUS non si trascina nella chat. Per una prova sul codice si prepara dopo, a mano, un archivio senza `vault/`.
