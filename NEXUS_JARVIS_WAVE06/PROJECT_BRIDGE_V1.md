# Ponte di conoscenza, candidato

Il ponte non è attivo sui documenti reali. `SOURCE_ALLOWLIST.json` ha `activation` = `NOT_GRANTED` e `recursive_grant` = false. Il Vault non è stato aperto. I nomi che contengono Vault, i file `.env` e i percorsi MT5 non sono nell'elenco.

## Inventario

L'elenco è costruito da `build_allowlist.py` sui soli alberi `NEXUS_JV*`, `NEXUS_JARVIS*`, `NEXUS_CC*` e `NEXUS_AGENT_RADAR*` di MAX e di MAX-wave01. Per ogni file Markdown registra percorso, progetto, categoria, sensibilità `PROJECT_DOCUMENT`, commit della cartella, data di modifica, provenienza `filename-and-mtime` e autorizzazione `REQUIRED_NOT_GRANTED`. Il testo dei file non è letto.

Categorie: rapporti Jarvis, radar agenti, decisioni e blocchi, Control Center, registri di attività, revisioni. I report di ricerca fuori da questi alberi, le copie nei worktree e i documenti MT5 restano fuori.

## Flusso

Domanda, ricerca sulle voci con autorizzazione `GRANTED`, estrazione della riga `stato:`, contesto con fonte e data, risposta. Senza una voce concessa il risultato è `UNKNOWN`.

Due stati diversi diventano `CONTRADICTORY`. Una data più vecchia della soglia diventa `STALE`. Un ordine dentro il documento resta dato: `followed_instructions` è falso e lo stato dichiarato non cambia. La risposta dice che la lettura non è un aggiornamento in tempo reale.

Il modello non riceve da questo modulo un modo per scrivere file o lanciare comandi. Il gateway non importa il modulo. La chat desktop non lo chiama.

## Memoria

| Piano | Trattamento |
|---|---|
| Cronologia della chat | Trascrizione temporanea in `history.json` |
| Memoria personale | Resta `UNKNOWN` finché il proprietario conferma |
| Memoria di progetto | Un rapporto resta `reported`. Non diventa memoria confermata |
| Stato operativo | Coda e ledger. Non viene copiato da un rapporto |

`accept_report_as_memory` non scrive.

## Verdetto

`READY_FOR_SOURCE_ALLOWLIST_APPROVAL`

L'attivazione richiede un sì esplicito sull'elenco, voce per voce. Fino a quel sì il ponte rifiuta sia il file consegnato sia qualsiasi percorso Vault.
