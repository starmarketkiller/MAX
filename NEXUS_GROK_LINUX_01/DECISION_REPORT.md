# Decisione

# NEEDS_GROK_ACCESS

Completamento: **64%**.

La documentazione ufficiale identifica il prodotto e il tipo di computer. Il computer di questo account non è stato raggiunto, quindi piano, identità Linux, sudo, Python, Git, persistenza reale e costo residuo restano non misurati. Nessuna prova T1, T2 o T3 è stata eseguita. Nessuna chiave è stata creata.

## Tre verdetti

1. **GROK AS RESEARCH AGENT: NEEDS_TESTING.** Il prodotto è descritto per leggere documenti e scrivere rapporti. La qualità su NEXUS non è stata misurata e il materiale privato non deve entrare nella prima prova.
2. **GROK AS CODING / REVIEW AGENT: NEEDS_TESTING.** Terminale e file sono parte del computer documentato. Python, Git e la ripetibilità dopo una sessione nuova non sono stati visti. Una review critica di NEXUS non è assegnata. Due Bot dello stesso utente non sono indipendenti.
3. **GROK AS ATTESTATION AUTHORITY: NEEDS_EXTERNAL_KEY_CUSTODY.** Questo verdetto non deriva dai primi due. Una chiave nella home o in `/workspace` è `AUTHORITY_NOT_SEPARATED`. Non c'è un KMS di firma indipendente dal workspace. Il disco di questo account è `PERSISTENCE_UNVERIFIED`.

## Prove eseguite

- Lettura delle pagine Cursor su Grok Bot, computer, sicurezza, team, prezzi e Vault delle credenziali, con date di aggiornamento 11 ottobre, 10 novembre e 11 novembre 2026.
- `environment-info`: nessun ambiente cloud collegato a questa esecuzione. Sistema Windows.
- API GitHub non autenticata: `starmarketkiller/MAX` è pubblico, ramo `main`.
- `git ls-files vault`: 407 percorsi tracciati, inclusa `vault/01-Trading/`. I corpi delle note non sono stati letti.
- Nessun comando sul computer Grok. Nessun push.

## Limiti

Il fornitore controlla la microVM. I Bot dello stesso account condividono file e credenziali da terminale. Il consumo di Grok Bot attinge al pool già usato da Cursor e Grok, quindi non è un ribasso automatico del costo degli agenti premium. Il piano effettivo di questo account è sconosciuto.

## Prossimi tre passi

1. Incollare in Grok Bot il prompt di ricognizione, con l'esecuzione locale su Never allow, e riportare l'output senza segreti.
2. Se identità, Python e Git ci sono, eseguire solo T1 su un pacchetto sintetico che non contiene `vault/`.
3. Lasciare la chiave di attestazione fuori da quel computer finché non esiste un custode che i Bot non possono leggere.
