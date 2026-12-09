# Audit dell’autorità di attestazione

Processo misurato: `DESKTOP-JNFS6CC\User`, token non elevato. Il gruppo Administrators è nel token solo per il diniego. Sul percorso `server\orchestrator_v1` l’ACE ereditata dà a `User` e a `Administrators` il controllo completo. `CodexSandboxUsers` ha lettura ed esecuzione.

| Prova | Risultato |
|---|---|
| Apertura in scrittura, `WRITE_DAC` e `WRITE_OWNER` su un file creato da questo token | riuscite |
| `icacls /deny` su scrittura, cancellazione, `WRITE_DAC` e `WRITE_OWNER` | il token poi non riapre il file e non ripristina l’ACE |
| Proprietario dopo il diniego | resta `User`. `registry_control` risponde `AUTHORITY_NOT_SEPARATED` |
| Registro assente | `REGISTRY_ABSENT` |
| Chiave di firma esterna | assente. `external_verifier_available` è falso |

Il diniego sull’ACE non è un confine. Lo stesso account scrive il file e poi può chiudere la porta; il proprietario resta lui. Un token elevato dello stesso account usa l’ACE `Administrators:(F)`. Per questo una cartella separata, sullo stesso profilo, non è stata usata come garanzia.

`load_registry` legge il controllo prima dei record. Se il controllo non è `SEPARATED`, i record non entrano nel bind. Un `mission_id` `SELF` con hash uguale ai byte non diventa `AVAILABLE`. Un secondo processo, sullo stesso file, ristampa `AUTHORITY_NOT_SEPARATED`.

Il parser dei byte resta per un’autorità che questo build non ha. `{not-json` è `REGISTRY_UNREADABLE` solo dopo `SEPARATED`. Un hash che non coincide con i byte letti non marca il documento come `attested`, nel bind puro. Quel bind non è raggiunto dal file di registro finché il controllo di sistema fallisce.

Nessun rapporto CC reale è stato attestato.
