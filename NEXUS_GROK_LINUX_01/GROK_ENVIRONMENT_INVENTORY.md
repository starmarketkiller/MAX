# Inventario dell'ambiente Grok

**Osservazione:** 12 novembre 2026, sera (Europe/Rome), dal PC Windows `DESKTOP-JNFS6CC`. Questo agente non è il computer di Grok Bot e non ha aperto una sessione su quella macchina.

## Prodotto

Grok Bot è l'agente con computer cloud descritto da Cursor il 10 e l'11 novembre 2026:

- [Panoramica e computer](https://docs.x.ai/grok-bot/computer-and-apps), aggiornata l'11 novembre 2026
- [Sicurezza](https://docs.x.ai/grok-bot/security), aggiornata il 10 novembre 2026
- [Team](https://docs.x.ai/grok-bot/teams-and-enterprises)
- [Domande frequenti](https://docs.x.ai/grok-bot/faq)

Il fornitore dell'infrastruttura è Cursor. Le app desktop e mobile mandano le richieste ai server Cursor. Il lavoro sul computer avviene in una microVM Firecracker, una per membro, negli Stati Uniti. Il modello è scelto da Grok Bot. Non c'è un selettore di modello per il cliente.

Non è un server dedicato dell'utente. La documentazione lo chiama computer cloud persistente del membro: kernel, memoria e dispositivi virtuali propri, isolato dagli altri utenti. Tutti i Bot dello stesso account condividono quel computer.

Due prodotti diversi, da non confondere con questo computer:

- Lo strumento di esecuzione codice delle API xAI è una sandbox Python temporanea, senza rete e senza stato fra una richiesta e l'altra. Documentazione aggiornata il 5 febbraio 2026.
- `grok` della CLI Grok Build applica un sandbox sul computer dove viene lanciato. Il profilo predefinito è spento. Non è il computer di Grok Bot.

## Cosa risulta dai documenti

| Proprietà | Documentazione | Questo account |
|---|---|---|
| Tipo | MicroVM Firecracker Linux, una per membro | Non raggiunta |
| Disponibilità | Il computer continua a lavorare con il portatile chiuso. Da inattivo va in ibernazione | Non misurata |
| Filesystem | Disco dichiarato durevole. `/workspace` è il posto dei file di progetto. Pacchetti installati a mano e ambienti Python non sopravvivono a Update, Recover o Reset | `PERSISTENCE_UNVERIFIED` |
| Terminale | Sì, sul computer cloud | Non eseguito |
| Python e Git | Non certificati da una prova su questa macchina. Gli script Enterprise presumono Linux basato su Debian | `UNVERIFIED` |
| Test | Il computer è fatto per comandi e file. Nessuna suite NEXUS è stata lanciata lì | Non eseguita |
| API | I Bot usano app collegate. I token OAuth restano nel backend Cursor | Nessuna app collegata da qui |
| Repository | GitHub è un connettore. Il Bot agisce come il membro che ha autorizzato | Nessun clone fatto da Grok |
| Piano e costi | Vedi sotto | Piano di questo account `UNVERIFIED` |
| Task da altri agenti | Un Bot può delegare a Cloud Agent e a subagent. Questo agente Windows non può inviare un task al computer Grok | Assente |

## Costi documentati, non addebitati

Nessun pagamento e nessuna registrazione sono stati fatti.

La pagina prezzi aggiornata l'11 ottobre 2026 elenca Free 0, Plus 8 dollari al mese, Premium 30, Super 100, Ultra 200. Grok Bot è incluso in Premium, Super e Ultra, non in Plus né in Free. Il consumo esce dal pool settimanale condiviso con Grok e Cursor, non da un budget separato. Le FAQ dicono anche che, su un piano Cursor precedente, Grok Bot è incluso nei piani individuali a pagamento e in Cursor Teams, e l'uso extra segue la fatturazione Cursor se l'on-demand è acceso.

Usare Grok Bot non crea un secondo conto gratuito per gli agenti premium. Quanto resti di questo account non è stato letto.

## Accesso da Cursor

`environment-info` di questa esecuzione non ha un ambiente cloud collegato. Il repository noto è `github.com/starmarketkiller/MAX`. Il sistema operativo di questa sessione è Windows. La ricognizione sul computer Linux va incollata in Grok Bot con `GROK_READ_ONLY_DISCOVERY_PROMPT.md`.
