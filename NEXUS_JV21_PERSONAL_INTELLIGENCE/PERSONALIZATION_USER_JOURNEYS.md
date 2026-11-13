# Percorsi di personalizzazione

Le schermate stanno nella finestra desktop che l’audit segna `MISSING`. I nomi sono la mappa, non una UI già costruita.

| Sezione | Cosa mostra | Azioni |
|---|---|---|
| Chi sono | Campi del profilo con `EMPTY` o `UNKNOWN` visibili | Conferma, rifiuto, svuota |
| I miei obiettivi | Solo righe `DECLARED` | Aggiungi, sostituisci |
| Progetti | Puntatori di `PROJECT_KNOWLEDGE_MODEL` | Apri il rapporto, non il Vault |
| Agenti | Matrice JV-19. Nessuno è integrato se serve il copia-incolla | Nessun avvio da qui |
| Memoria | Tre livelli, filtro per sensibilità | Cerca, modifica, esporta, elimina |
| Autorizzazioni | Sidecar e revoche | Revoca |
| Notifiche | Preferenza. Default locale | Cambia canale solo con un sì |
| Cronologia | Episodi e ledger | Filtra per `task_id` |

Ciclo di correzione:

1. Jarvis formula una risposta e marca cosa è fatto, cosa è ipotesi, cosa è raccomandazione.
2. Il proprietario corregge un dettaglio.
3. Jarvis propone un record `PERSONAL` o `PROJECT` con il testo corretto.
4. Il proprietario conferma o rifiuta.
5. Il record confermato ha un id nuovo. Il precedente, se c’era, diventa `SUPERSEDED`.

Il ciclo non riscrive il PONG delle 01:33, l’11/11 del JV-20 o un risultato di test.

Suggerimenti: Jarvis può proporre il passo successivo di un rapporto. Non lo esegue se il sidecar non lo autorizza. Lo stato dei lavori cita la coda. Se la coda manca, dice `QUEUE_ABSENT`.
