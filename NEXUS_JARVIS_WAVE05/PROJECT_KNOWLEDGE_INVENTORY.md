# Inventario delle fonti NEXUS

Verifica del 13 novembre 2026, Europe/Rome. Il Vault non è stato aperto né elencato. I file `.env` non sono stati letti. Proprietario letto dalle ACL: `DESKTOP-JNFS6CC\User`. Nessuna autorizzazione è stata modificata.

Tre piani, tenuti distinti:

- **esiste** nel disco;
- **accessibile** al programma, se un grant o un percorso del codice può leggerlo;
- **usato** nella risposta della chat desktop.

## Fonti

| Fonte | Percorso | Formato | Aggiornamento osservato | Desktop | Affidabilità | Segreti |
|---|---|---|---|---|---|---|
| Repository MAX | `C:\Users\User\ClaudeWork\MAX` | git, branch `cursor/jv22-personal-os-1242`, `c34ac0c` | 13 novembre 2026, 01:38 | Non è il repo della finestra | Codice e report, non uno stato vivo | `.env` presente, non letto |
| Worktree desktop | `C:\Users\User\ClaudeWork\MAX-wave01` | git, branch `cursor/jv-wave05-1242`, parent `f002096` | 13 novembre 2026, 15:20 | È il codice lanciato dalla finestra | Codice candidato | `.env` assente in questo worktree. La finestra riceve il percorso `.env` di MAX |
| Report JV | `NEXUS_JV06` … `NEXUS_JV24` nei due alberi | Markdown | Variabile per cartella | La skill di stato legge solo JV-06 e JV-07, e solo nel tab Stato | Report, non risultati attestati | Non ispezionati uno per uno |
| Report CC | `NEXUS_CC00_DISCOVERY`, `NEXUS_CC01_INTEGRATION` in MAX. Assenti come cartelle top-level in MAX-wave01 | Markdown | Non aperti in questa wave | La skill li cerca nel repo passato alla finestra, cioè MAX-wave01, dove quelle cartelle non sono in cima | Report | Non letti |
| Radar agenti | `NEXUS_AGENT_RADAR_01` … `_07` | Markdown | Presenti in entrambi gli alberi | Nessun collegamento alla chat | Report di progetto | Non letti |
| Coda e ledger | `server/orchestrator_v1/runtime_state/task_queue_v1.json` e `event_ledger_v1.jsonl` | JSON / JSONL | Assenti in MAX e in MAX-wave01 | Lo stato può dire `QUEUE_ABSENT`. La chat non riceve quel pacchetto da sola | Assenza verificata del file | Nessun file da leggere |
| Memoria della finestra | `%LOCALAPPDATA%\NEXUS\jarvis-desktop\history.json` | JSON | 13 novembre 2026, 16:20 | Cronologia della conversazione. Non è memoria JV-21 | Temporanea, confermata solo come trascrizione | Può contenere testo dell'utente. Non è stato aperto |
| Profilo manuale | `%LOCALAPPDATA%\NEXUS\jarvis-desktop\profile.json` | JSON | 13 novembre 2026, 10:53 | Quattro categorie. La chat non le scrive e non le inserisce nel prompt | Confermato solo se l'utente salva | Non aperto |
| Vault MAX | `C:\Users\User\ClaudeWork\MAX\vault` | Directory | 17 ottobre 2026, 20:09 | Nessun collegamento | Non classificato nel contenuto | Non aperto |
| Vault wave01 | `C:\Users\User\ClaudeWork\MAX-wave01\vault` | Directory | 13 novembre 2026, 13:30 | Nessun collegamento | Non classificato nel contenuto | Non aperto |
| Indici esistenti | Skill `jarvis_v1.awareness` e sandbox dei report JV-06, JV-07, CC-00, CC-01, coda, ledger, `.git/HEAD` | Python | Nel worktree | Usati dal pulsante `Aggiorna stato`, non da `Invia` | Pacchetto letto, con limiti espliciti | Il sandbox rifiuta `.env` |

## Cosa entra davvero in una risposta

`Invia` costruisce il prompt desktop in `build_chat_prompt` e lo manda al gateway. Non allega report, coda, profilo né Vault. Senza un blocco dati del programma, lo stato NEXUS nel prompt è dichiarato `UNKNOWN`.

`Aggiorna stato` chiama `get_nexus_status` in sola lettura. Il risultato resta nel tab Stato. Non torna nel messaggio successivo, perché la cronologia salvata non include quel tab.

I report JV-21 e JV-22 esistono come progetto. Non sono nel sandbox della skill di stato e non sono consultati dalla chat.

## Provenienza e accesso

I file di questa tabella sono locali, proprietario Windows `DESKTOP-JNFS6CC\User`. L'accesso del programma è più stretto dell'accesso del disco: il sandbox rifiuta un percorso fuori dalla lista, e la chat non usa neppure tutta la lista. Il Vault è esistente e non autorizzato per questa wave.
