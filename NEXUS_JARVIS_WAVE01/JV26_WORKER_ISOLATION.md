# JV-26 — isolamento del worker Aider

**Stato:** PARTIAL.
**Commit di base:** `dbb5373`. Nessun processo Aider è stato avviato.

## Evidenze riprese

AR05 ha mostrato che il virtualenv non isola: Aider, con lo stesso utente Windows, ha creato `%USERPROFILE%\.aider`. AR07 ha eseguito tre prove sintetiche sotto `%TEMP%`, con deny ACL e home reindirizzata. Il canarino esterno è rimasto invariato. Il residuo resta: il proprietario del file può cambiare la DACL, il campionamento dei processi ha un buco di 0,3 s e `abs_root_path` può uscire dalla radice.

## Soluzione

Il primo worker reale va eseguito con un account Windows limitato, non con il virtualenv.

| Superficie | Regola |
|---|---|
| File consentiti | Solo la copia sintetica del progetto, creata per quella esecuzione |
| File vietati | `.env`, credenziali, `MQL5/**`, tutto ciò che è fuori dalla copia |
| Vault | Nessun percorso, né in lettura né in scrittura |
| Directory temporanea | Sotto la home reindirizzata dell'account limitato |
| Home reale | Negata. La home del worker è una directory dedicata |
| Scrittura fuori perimetro | Negata dalla policy e, nell'esecuzione reale, dall'account |
| Rete | Negata finché `network_authorized` non è true |
| Processi figli | Solo gli eseguibili elencati nell'autorizzazione, nelle prove `git.exe` |
| Stop e timeout | Il processo ha un budget. Allo scadere viene terminato e il report è `TIMEOUT` |
| Patch proposta | Digest diverso o senza `approved_by`: resta `PROPOSED` |
| Patch autorizzata | Stesso digest e un approvatore esplicito: `AUTHORIZED` |
| Report e audit | Stato, digest e motivo del rifiuto. Nessun testo di credenziale |

`virtualenv_is_sandbox` restituisce sempre false. La policy in `isolation_policy.py` è il controllo precedente al processo. Non crea l'account e non apre MAX né il Vault.

Una copia sotto il profilo dell'utente attuale riceve il motivo `inside_synthetic_copy_same_user`: il percorso è quello della prova, ma l'isolamento del sistema operativo non c'è. Per questo E04 resta `NOT_STARTED`.

## Test

Eseguiti: 2 test in `test_jv26_isolation_policy.py`, con directory sintetiche.

Solo proposti: creare l'account limitato, lanciare Aider su una copia sintetica, ripetere il canarino e confrontare l'hash del Vault prima e dopo.

## Rischi e autorizzazioni

Manca l'autorizzazione a creare un account o una VM. Senza quel sì il worker reale non parte. Due processi dello stesso utente non sono un isolamento.

## Prossime tre azioni

1. Autorizzare la creazione di un account locale senza diritti sul Vault e su `C:\Users\User\ClaudeWork\MAX`.
2. Preparare una copia sintetica di pochi file, senza `.env`.
3. Eseguire una sola prova Aider con timeout, poi cancellare la copia.
